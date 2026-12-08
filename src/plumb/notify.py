"""Notifications on state changes only, delivered through Apprise."""

from __future__ import annotations

import asyncio
import functools
import logging
from collections import Counter
from collections.abc import Callable
from typing import Literal
from urllib.parse import quote

from .config import NotificationsConfig
from .diff import DOWN, Drift
from .history import InstanceState
from .items import SETTING_LABELS, Setting

log = logging.getLogger(__name__)

Event = Literal[
    "drift_found",
    "drift_cleared",
    "instance_unreachable",
    "login_failed",
    "instance_recovered",
    "gravity_failed",
    "auto_reverted",
]

EVENT_WORDS = {
    "drift_found": "has Drift",
    "drift_cleared": "is in step",
    "instance_unreachable": "is unreachable",
    "login_failed": "rejected Plumb's password",
    "instance_recovered": "is reachable again",
    "gravity_failed": "gravity rebuild failed",
    "auto_reverted": "was Auto-reverted",
}
REPLICA_EVENTS = ("drift_found", "drift_cleared", "auto_reverted")  # link to the Drift view


def _drift_events(old_fp: str, new_fp: str) -> list[Event]:
    if new_fp and new_fp != old_fp:
        return ["drift_found"]
    if old_fp and not new_fp:
        return ["drift_cleared"]
    return []


def transitions(prev: InstanceState | None, new: InstanceState) -> list[Event]:
    if new.status in ("stale", "rebuilding"):
        return []
    was_reachable = prev is None or prev.status not in DOWN
    old_fp = prev.drift_fingerprint if prev else ""
    if new.status in DOWN:
        if prev is not None and prev.status == new.status:
            return []
        return ["login_failed" if new.status == "login_failed" else "instance_unreachable"]
    if not was_reachable:
        # the stored fingerprint is the last reachable one, since unreachable keeps it
        return ["instance_recovered", *_drift_events(old_fp, new.drift_fingerprint)]
    return _drift_events(old_fp, new.drift_fingerprint)


def drift_summary(drift: list[Drift]) -> str:
    counts = Counter(d.setting for d in drift)
    parts = [f"{counts[s]} {SETTING_LABELS[s].lower()}" for s in Setting if counts[s]]
    return f"{len(drift)} Drift ({', '.join(parts)})" if drift else "no Drift"


def _path(event: Event, instance: str) -> str:
    """Where a notification about one Instance links to."""
    if event == "auto_reverted":  # what it changed, rather than the Drift that's left
        return f"/history?instance={quote(instance)}&by=auto"
    return f"/replicas/{instance}" if event in REPLICA_EVENTS else "/"


class Notifier:
    def __init__(
        self,
        cfg: NotificationsConfig,
        public_url: str | None,
        send: Callable[[str, str], None] | None = None,
    ):
        self._pending: set[asyncio.Future] = set()  # held so a running send isn't collected
        self._given = send  # a test's send survives reconfigure
        self.reconfigure(cfg, public_url)

    def reconfigure(self, cfg: NotificationsConfig, public_url: str | None) -> None:
        """Use new notification settings, as the Settings page saves them."""
        self.cfg = cfg
        self.public_url = public_url.rstrip("/") if public_url else None
        self._send = self._given
        if self._given is None and cfg.urls:
            import apprise

            client = apprise.Apprise()
            for url in cfg.urls:
                client.add(url)
            self._send = self.in_background(
                lambda title, body: client.notify(title=title, body=body)
            )

    def in_background(self, send: Callable[[str, str], None]) -> Callable[[str, str], None]:
        """Run a blocking send in the executor so a slow server can't freeze the event loop."""

        def run(title: str, body: str) -> None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return send(title, body)  # sync caller: nothing to block
            fut = loop.run_in_executor(None, functools.partial(send, title, body))
            self._pending.add(fut)
            fut.add_done_callback(functools.partial(self._sent, title))

        return run

    def _sent(self, title: str, fut: asyncio.Future) -> None:
        self._pending.discard(fut)
        if not fut.cancelled() and (err := fut.exception()):
            log.error("notification (%s) could not be sent", title, exc_info=err)

    def emit(self, event: Event, instance: str, body: str) -> None:
        title = f"Plumb: {instance} {EVENT_WORDS[event]}"
        self._deliver(event, title, body, _path(event, instance))

    def emit_grouped(self, event: Event, items: list[tuple[str, str]]) -> None:
        """One notification for several Replicas; items are (replica, summary)."""
        if len(items) == 1:
            name, summary = items[0]
            return self.emit(event, name, f"{name}: {summary}")
        if not items:
            return
        n = len(items)
        title = {
            "drift_found": f"Plumb: Drift on {n} Replicas",
            "drift_cleared": f"Plumb: {n} Replicas are in step",
            "auto_reverted": f"Plumb: Auto-revert on {n} Replicas",
        }[event]
        lines = []
        for name, summary in items:  # each Replica with its own link, not one to the Dashboard
            lines.append(f"{name}: {summary}")
            if self.public_url:
                lines.append(f"{self.public_url}{_path(event, name)}")
        self._deliver(event, title, "\n".join(lines), None)

    def _deliver(self, event: Event, title: str, body: str, path: str | None) -> None:
        if not self.cfg.urls or not getattr(self.cfg.events, event) or self._send is None:
            return
        if self.public_url and path is not None:
            body = f"{body}\n{self.public_url}{path}"
        try:
            self._send(title, body)
        except Exception:
            log.exception("notification %s (%s) could not be sent", event, title)

    def send_test(self) -> tuple[bool, str]:
        """Send a test to the saved URLs now and say whether it worked. Blocking, on purpose."""
        if not self.cfg.urls:
            return False, "No notification URLs are saved."
        title = "Plumb: test notification"
        body = "Plumb can send you notifications."
        if self.public_url:
            body = f"{body}\n{self.public_url}/settings"
        try:
            if self._given is not None:
                self._given(title, body)
                return True, "Sent."
            import apprise

            client = apprise.Apprise()
            for url in self.cfg.urls:
                if not client.add(url):  # the message never includes the URL: it holds tokens
                    return False, "Apprise doesn't recognise one of the saved URLs."
            if client.notify(title=title, body=body):
                return True, "Sent."
            return False, "Apprise couldn't deliver it. Check the URLs, then save them again."
        except Exception as err:
            return False, f"Sending failed: {type(err).__name__}"
