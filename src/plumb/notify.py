"""Notifications on state changes only, delivered through Apprise."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from typing import Literal

from .config import NotificationsConfig
from .diff import Drift
from .history import InstanceState
from .items import SETTING_LABELS, Setting

log = logging.getLogger(__name__)

Event = Literal[
    "drift_found", "drift_cleared", "instance_unreachable", "instance_recovered", "gravity_failed"
]

EVENT_WORDS = {
    "drift_found": "has Drift",
    "drift_cleared": "is in step",
    "instance_unreachable": "is unreachable",
    "instance_recovered": "is reachable again",
    "gravity_failed": "gravity rebuild failed",
}


def _drift_events(old_fp: str, new_fp: str) -> list[Event]:
    if new_fp and new_fp != old_fp:
        return ["drift_found"]
    if old_fp and not new_fp:
        return ["drift_cleared"]
    return []


def transitions(prev: InstanceState | None, new: InstanceState) -> list[Event]:
    if new.status in ("stale", "rebuilding"):
        return []
    was_reachable = prev is None or prev.status != "unreachable"
    old_fp = prev.drift_fingerprint if prev else ""
    if new.status == "unreachable":
        return ["instance_unreachable"] if was_reachable else []
    if not was_reachable:
        # the stored fingerprint is the last reachable one, since unreachable keeps it
        return ["instance_recovered", *_drift_events(old_fp, new.drift_fingerprint)]
    return _drift_events(old_fp, new.drift_fingerprint)


def drift_summary(drift: list[Drift]) -> str:
    counts = Counter(d.setting for d in drift)
    parts = [f"{counts[s]} {SETTING_LABELS[s].lower()}" for s in Setting if counts[s]]
    return f"{len(drift)} Drift ({', '.join(parts)})" if drift else "no Drift"


class Notifier:
    def __init__(
        self,
        cfg: NotificationsConfig,
        public_url: str | None,
        send: Callable[[str, str], None] | None = None,
    ):
        self.cfg = cfg
        self.public_url = public_url.rstrip("/") if public_url else None
        self._send = send
        if send is None and cfg.urls:
            import apprise

            client = apprise.Apprise()
            for url in cfg.urls:
                client.add(url)
            self._send = lambda title, body: client.notify(title=title, body=body)

    def emit(self, event: Event, instance: str, body: str) -> None:
        if not self.cfg.urls or not getattr(self.cfg.events, event) or self._send is None:
            return
        title = f"Plumb: {instance} {EVENT_WORDS[event]}"
        if self.public_url:
            link = (
                f"{self.public_url}/replicas/{instance}"
                if event in ("drift_found", "drift_cleared")
                else f"{self.public_url}/"
            )
            body = f"{body}\n{link}"
        try:
            self._send(title, body)
        except Exception:
            log.exception("notification %s for %s could not be sent", event, instance)
