"""End to end against two real Pi-hole v6 containers. Run with PLUMB_INTEGRATION=1."""

import httpx
import pytest
from pihole_containers import PASSWORD, URLS, compose, wait_until_up

from plumb.config import NotificationsConfig
from plumb.diff import DriftKind
from plumb.history import HistoryStore
from plumb.items import Item, Setting
from plumb.notify import Notifier
from plumb.pihole import PiholeClient
from plumb.runner import Runner

pytestmark = pytest.mark.integration

REGEX = r"(^|\.)ads\.example\.com$"
KIDS = Item(Setting.GROUPS, ("kids",), {"enabled": True, "comment": "kids devices"})
LIST = Item(
    Setting.BLOCKLISTS,
    ("https://example.com/plumb-test.txt", "block"),
    {"enabled": True, "comment": "", "groups": ["Default", "kids"]},
)
EXACT = Item(
    Setting.DOMAINS,
    ("tracker.example.com", "deny", "exact"),
    {"enabled": True, "comment": "", "groups": ["Default"]},
)
REGEX_ITEM = Item(
    Setting.DOMAINS,
    (REGEX, "deny", "regex"),
    {"enabled": True, "comment": "", "groups": ["Default"]},
)
CLIENT = Item(Setting.CLIENTS, ("192.168.50.0/24",), {"comment": "", "groups": ["kids"]})
HOST = Item(Setting.LOCAL_DNS, ("192.168.50.10", "nas.lan"), {})
CNAME = Item(Setting.CNAMES, ("files.lan",), {"target": "nas.lan", "ttl": None})
SEED = [KIDS, LIST, EXACT, REGEX_ITEM, CLIENT, HOST, CNAME]
EXTRA_ALLOW = Item(
    Setting.DOMAINS,
    ("allowed.example.com", "allow", "exact"),
    {"enabled": True, "comment": "", "groups": ["Default"]},
)


def keys(drift):
    return {(d.setting, d.key): d.kind for d in drift}


def open_sessions(url: str) -> int:
    login = httpx.post(f"{url}/api/auth", json={"password": PASSWORD}, verify=False).json()
    sid = login["session"]["sid"]
    try:
        r = httpx.get(f"{url}/api/auth/sessions", headers={"X-FTL-SID": sid}, verify=False)
        return len(r.json()["sessions"]) - 1  # minus this one
    finally:
        httpx.delete(f"{url}/api/auth", headers={"X-FTL-SID": sid}, verify=False)


async def test_full_flow(cfg):
    sent: list[str] = []
    notifier = Notifier(
        NotificationsConfig(urls=["json://x"]), None, send=lambda title, body: sent.append(title)
    )
    runner = Runner(cfg, HistoryStore(cfg.database), notifier)

    # 1. seed the Primary
    async with PiholeClient(cfg.primary) as ph:
        for item in SEED:
            await ph.create(item)

    # 2. everything is Missing on the Replica
    result = await runner.check()
    drift = keys(result.drift["replica"])
    for item in SEED:
        assert drift.get((item.setting, item.key)) == DriftKind.MISSING, item

    # 3. Revert everything
    selection = [(d.setting, d.key) for d in result.drift["replica"]]
    results = await runner.apply("revert", "replica", selection, "admin")
    assert all(r.ok for r in results), [r for r in results if not r.ok]
    await runner.wait_for_gravity()
    result = await runner.check()
    assert result.drift["replica"] == []
    assert "Plumb: replica is in step" in sent

    # 4. make Drift on the Replica directly
    async with PiholeClient(cfg.replicas[0]) as ph:
        await ph.create(EXTRA_ALLOW)
        await ph.update(Item(LIST.setting, LIST.key, {**LIST.fields, "comment": "edited"}))
        await ph.update(Item(CLIENT.setting, CLIENT.key, {**CLIENT.fields, "groups": []}))

    # 5. exactly those three
    result = await runner.check()
    assert keys(result.drift["replica"]) == {
        (EXTRA_ALLOW.setting, EXTRA_ALLOW.key): DriftKind.EXTRA,
        (LIST.setting, LIST.key): DriftKind.CHANGED,
        (CLIENT.setting, CLIENT.key): DriftKind.CHANGED,
    }

    # 6. Promote the extra allow domain
    results = await runner.apply(
        "promote", "replica", [(EXTRA_ALLOW.setting, EXTRA_ALLOW.key)], "admin"
    )
    assert results[0].ok, results
    async with PiholeClient(cfg.primary) as ph:
        assert EXTRA_ALLOW.key in (await ph.snapshot())[Setting.DOMAINS]

    # 7. Undo the Promote
    promote_entry = runner.history.list(action="promote")[0]
    assert (await runner.undo(promote_entry.id, "admin")).ok
    async with PiholeClient(cfg.primary) as ph:
        assert EXTRA_ALLOW.key not in (await ph.snapshot())[Setting.DOMAINS]

    # 8. Revert the rest
    result = await runner.check()
    selection = [(d.setting, d.key) for d in result.drift["replica"]]
    assert all(r.ok for r in await runner.apply("revert", "replica", selection, "admin"))
    await runner.wait_for_gravity()
    assert (await runner.check()).drift["replica"] == []

    # 9. no leaked sessions
    for url in URLS.values():
        assert open_sessions(url) == 0, url

    # 10. unreachable, then recovered
    compose("stop", "replica")
    try:
        assert (await runner.check()).statuses["replica"] == "unreachable"
        assert "Plumb: replica is unreachable" in sent
    finally:
        compose("start", "replica")
        wait_until_up(URLS["replica"])
    await runner.check()
    assert "Plumb: replica is reachable again" in sent


async def test_auto_revert(cfg):
    """A Primary edit reaches an opted-in Replica in one Check, recorded as actor auto."""
    cfg.replicas[0].auto_revert = True
    runner = Runner(cfg, HistoryStore(cfg.database), Notifier(NotificationsConfig(), None))
    await runner.check()  # whatever an earlier test left behind is Auto-reverted first
    await runner.wait_for_gravity()
    before = runner.history.count()

    edit = Item(
        Setting.DOMAINS,
        ("auto.example.com", "deny", "exact"),
        {"enabled": True, "comment": "", "groups": ["Default"]},
    )
    async with PiholeClient(cfg.primary) as ph:
        await ph.create(edit)

    result = await runner.check()
    assert result.drift["replica"] == []
    assert result.statuses["replica"] == "ok"
    async with PiholeClient(cfg.replicas[0]) as ph:
        assert (await ph.snapshot())[Setting.DOMAINS].get(edit.key) == edit
    entries = runner.history.list()
    assert runner.history.count() == before + 1
    assert (entries[0].actor, entries[0].action, entries[0].ok) == ("auto", "revert", True)
    assert (entries[0].instance, entries[0].item_key) == ("replica", edit.key)
    for url in URLS.values():
        assert open_sessions(url) == 0, url
