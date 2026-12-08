import asyncio
import time

import pytest
from fakes import bl, dom

from plumb.config import NotificationEvents, NotificationsConfig
from plumb.diff import Drift, DriftKind
from plumb.history import InstanceState
from plumb.notify import Notifier, drift_summary, transitions


def st(status="ok", fp=""):
    return InstanceState("ph2", status, fp, None)


@pytest.mark.parametrize(
    "prev,new,events",
    [
        (None, st(), []),
        (None, st("drift", "a"), ["drift_found"]),
        (st(), st("unreachable"), ["instance_unreachable"]),
        (st("unreachable"), st("unreachable"), []),
        (st(), st("login_failed"), ["login_failed"]),
        (st("login_failed"), st("login_failed"), []),
        (st("unreachable"), st("login_failed"), ["login_failed"]),
        (st("login_failed"), st("unreachable"), ["instance_unreachable"]),
        (st("login_failed", "a"), st("drift", "a"), ["instance_recovered"]),
        (st("unreachable"), st(), ["instance_recovered"]),
        (st("unreachable", "a"), st("drift", "b"), ["instance_recovered", "drift_found"]),
        (st("unreachable", "a"), st("drift", "a"), ["instance_recovered"]),
        (st("unreachable", "a"), st(), ["instance_recovered", "drift_cleared"]),
        (st(), st("drift", "a"), ["drift_found"]),
        (st("drift", "a"), st("drift", "b"), ["drift_found"]),
        (st("drift", "a"), st(), ["drift_cleared"]),
        (st("drift", "a"), st("drift", "a"), []),
        (st("drift", "a"), st("stale", ""), []),
        (st(), st("rebuilding", "a"), []),
    ],
)
def test_transitions(prev, new, events):
    assert transitions(prev, new) == events


def notifier(events=None, urls=("json://x",), public_url=None):
    sent = []
    cfg = NotificationsConfig(urls=list(urls), events=events or NotificationEvents())
    return Notifier(cfg, public_url, send=lambda t, b: sent.append((t, b))), sent


def test_emit_respects_toggles_and_urls():
    n, sent = notifier(NotificationEvents(drift_found=False))
    n.emit("drift_found", "ph2", "x")
    n.emit("drift_cleared", "ph2", "y")
    assert sent == [("Plumb: ph2 is in step", "y")]
    n, sent = notifier(urls=())
    n.emit("drift_found", "ph2", "x")
    assert sent == []


def test_emit_never_raises():
    def boom(title, body):
        raise RuntimeError("down")

    Notifier(NotificationsConfig(urls=["json://x"]), None, send=boom).emit(
        "gravity_failed", "ph2", "x"
    )


def test_links_only_with_public_url():
    n, sent = notifier(public_url="https://plumb.lan/")
    n.emit("drift_found", "ph2", "3 Drift")
    n.emit("instance_unreachable", "ph2", "down")
    assert sent[0][1] == "3 Drift\nhttps://plumb.lan/replicas/ph2"
    assert sent[1][1].endswith("\nhttps://plumb.lan/")
    n, sent = notifier()
    n.emit("drift_found", "ph2", "3 Drift")
    assert sent[0][1] == "3 Drift"


def test_drift_summary():
    drift = [
        Drift("ph2", i.setting, i.key, DriftKind.EXTRA, None, i)
        for i in (bl("a"), bl("b"), dom("x.com"))
    ]
    assert drift_summary(drift) == "3 Drift (2 blocklists, 1 domain rules)"
    assert drift_summary([]) == "no Drift"


def test_grouped_three_replicas_one_message():
    n, sent = notifier(public_url="https://plumb.lan")
    n.emit_grouped("drift_found", [("ph2", "1 Drift"), ("ph3", "2 Drift"), ("ph4", "3 Drift")])
    assert sent == [
        (
            "Plumb: Drift on 3 Replicas",
            "ph2: 1 Drift\nhttps://plumb.lan/replicas/ph2\n"
            "ph3: 2 Drift\nhttps://plumb.lan/replicas/ph3\n"
            "ph4: 3 Drift\nhttps://plumb.lan/replicas/ph4",
        )
    ]


def test_grouped_one_replica_is_unchanged():
    n, sent = notifier(public_url="https://plumb.lan")
    n.emit_grouped("drift_found", [("ph2", "3 Drift")])
    assert sent == [("Plumb: ph2 has Drift", "ph2: 3 Drift\nhttps://plumb.lan/replicas/ph2")]


def test_grouped_respects_switch():
    n, sent = notifier(NotificationEvents(drift_found=False))
    n.emit_grouped("drift_found", [("ph2", "x"), ("ph3", "y")])
    n.emit_grouped("drift_cleared", [("ph2", "x"), ("ph3", "y")])
    assert [t for t, _ in sent] == ["Plumb: 2 Replicas are in step"]


def background_notifier(send):
    n = Notifier(NotificationsConfig(urls=["json://x"]), None)
    n._send = n.in_background(send)
    return n


async def test_slow_send_does_not_block_the_loop():
    done = []
    n = background_notifier(lambda t, b: (time.sleep(0.3), done.append(t)))
    start = time.monotonic()
    n.emit("drift_found", "ph2", "body")
    assert time.monotonic() - start < 0.1 and not done
    await asyncio.gather(*n._pending)
    assert done == ["Plumb: ph2 has Drift"]
    assert not n._pending


async def test_failing_background_send_is_logged(caplog):
    def boom(t, b):
        raise RuntimeError("ntfy down")

    n = background_notifier(boom)
    n.emit("drift_found", "ph2", "body")
    await asyncio.gather(*n._pending, return_exceptions=True)
    await asyncio.sleep(0)
    assert "could not be sent" in caplog.text and "ntfy down" in caplog.text


def test_send_without_a_running_loop_is_inline():
    sent = []
    background_notifier(lambda t, b: sent.append(t)).emit("drift_found", "ph2", "body")
    assert sent == ["Plumb: ph2 has Drift"]


def test_auto_reverted_links_to_what_it_changed():
    n, sent = notifier(public_url="https://plumb.lan")
    n.emit_grouped("auto_reverted", [("ph2", "Reverted 1")])
    n.emit_grouped("auto_reverted", [("ph2", "Reverted 1"), ("ph3", "Reverted 2")])
    assert sent[0][1].endswith("https://plumb.lan/history?instance=ph2&by=auto")
    assert sent[1][1] == (
        "ph2: Reverted 1\nhttps://plumb.lan/history?instance=ph2&by=auto\n"
        "ph3: Reverted 2\nhttps://plumb.lan/history?instance=ph3&by=auto"
    )


def test_send_test_without_urls_says_so():
    assert Notifier(NotificationsConfig(), None).send_test() == (
        False,
        "No notification URLs are saved.",
    )


def test_send_test_uses_the_injected_send():
    sent = []
    cfg = NotificationsConfig(urls=["json://user:secret-token@host"])
    n = Notifier(cfg, "https://plumb.lan", send=lambda t, b: sent.append((t, b)))
    assert n.send_test() == (True, "Sent.")
    assert sent == [
        (
            "Plumb: test notification",
            "Plumb can send you notifications.\nhttps://plumb.lan/settings",
        )
    ]


def test_send_test_failure_names_the_error_not_the_url():
    def boom(t, b):
        raise RuntimeError("secret-token")

    cfg = NotificationsConfig(urls=["json://user:secret-token@host"])
    ok, message = Notifier(cfg, None, send=boom).send_test()
    assert (ok, message) == (False, "Sending failed: RuntimeError")
    assert "secret-token" not in message
