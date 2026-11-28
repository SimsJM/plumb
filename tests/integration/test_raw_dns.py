"""Records stored with odd case and spacing must still be deletable. PLUMB_INTEGRATION=1."""

import time
from contextlib import contextmanager
from urllib.parse import quote

import httpx
import pytest
from pihole_containers import PASSWORD

from plumb.config import NotificationsConfig
from plumb.diff import DriftKind
from plumb.history import HistoryStore
from plumb.items import Item, Setting
from plumb.notify import Notifier
from plumb.pihole import PiholeClient
from plumb.runner import Runner

pytestmark = pytest.mark.integration

RAW_HOST = "192.168.50.20 Raw-NAS.lan"
HOST_KEY = ("192.168.50.20", "raw-nas.lan")
RAW_CNAME = "Raw.LAN,Old.lan"
RAW_CNAME_KEY = ("raw.lan",)
PRIMARY_CNAME = Item(Setting.CNAMES, RAW_CNAME_KEY, {"target": "new.lan", "ttl": None})


@contextmanager
def api(url: str):
    sid = httpx.post(f"{url}/api/auth", json={"password": PASSWORD}, verify=False).json()[
        "session"
    ]["sid"]
    headers = {"X-FTL-SID": sid}
    try:
        yield lambda method, path: httpx.request(
            method, f"{url}{path}", headers=headers, verify=False
        )
    finally:
        httpx.delete(f"{url}/api/auth", headers={"X-FTL-SID": sid}, verify=False)


def raw_list(url: str, key: str) -> list[str]:
    for _ in range(60):  # a CNAME write restarts FTL, which drops connections for a moment
        try:
            with api(url) as call:
                return call("GET", f"/api/config/dns/{key}").json()["config"]["dns"][key]
        except (httpx.TransportError, KeyError, ValueError):
            time.sleep(0.5)
    raise TimeoutError(url)


def seed_raw(url: str, kind: str, raw: str) -> None:
    with api(url) as call:
        r = call("PUT", f"/api/config/dns/{kind}/{quote(raw, safe='')}")
        assert r.status_code < 300, r.text


async def test_revert_raw_dns_records(cfg):
    runner = Runner(cfg, HistoryStore(cfg.database), Notifier(NotificationsConfig(), None))
    replica = cfg.replicas[0].url
    seed_raw(replica, "hosts", RAW_HOST)
    seed_raw(replica, "cnameRecords", RAW_CNAME)
    stored = raw_list(replica, "hosts") + raw_list(replica, "cnameRecords")
    print("stored on the Replica:", stored)  # shows whether Pi-hole kept the raw text

    async with PiholeClient(cfg.primary) as ph:
        await ph.create(PRIMARY_CNAME)
    try:
        drift = {(d.setting, d.key): d.kind for d in (await runner.check()).drift["replica"]}
        assert drift[(Setting.LOCAL_DNS, HOST_KEY)] == DriftKind.EXTRA
        assert drift[(Setting.CNAMES, RAW_CNAME_KEY)] == DriftKind.CHANGED

        selection = [(Setting.LOCAL_DNS, HOST_KEY), (Setting.CNAMES, RAW_CNAME_KEY)]
        results = await runner.apply("revert", "replica", selection, "admin")
        assert all(r.ok for r in results), results

        assert not [h for h in raw_list(replica, "hosts") if "raw-nas.lan" in h.lower()]
        cnames = [c.replace(" ", "").lower() for c in raw_list(replica, "cnameRecords")]
        assert "raw.lan,new.lan" in cnames
        assert "raw.lan,old.lan" not in cnames
    finally:
        async with PiholeClient(cfg.primary) as ph:
            await ph.delete(PRIMARY_CNAME)
