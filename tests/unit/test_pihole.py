import json
from pathlib import Path

import httpx
import pytest
import respx

from plumb import pihole
from plumb.config import InstanceConfig
from plumb.items import Item, Setting
from plumb.pihole import InstanceUnreachable, PiholeClient, PiholeError

BASE = "https://ph.lan"
RAW = json.loads((Path(__file__).parent / "fixtures" / "primary.json").read_text())
CFG = InstanceConfig(name="ph", url=BASE, password="pw")


def ftl(uptime: float) -> httpx.Response:
    return httpx.Response(200, json={"ftl": {"uptime": uptime}})


@pytest.fixture
def api(monkeypatch):
    uptimes = iter(range(10**6, 0, -1))  # falls on every read: each CNAME write sees a restart
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        mock.post("/api/auth").respond(json={"session": {"valid": True, "sid": "SID1"}})
        mock.get("/api/info/ftl").mock(side_effect=lambda _: ftl(next(uptimes)))
        mock.delete("/api/auth").respond(204)
        mock.get("/api/groups").respond(json={"groups": RAW["groups"]})
        mock.get("/api/lists").respond(json={"lists": RAW["lists"]})
        mock.get("/api/domains").respond(json={"domains": RAW["domains"]})
        mock.get("/api/clients").respond(json={"clients": RAW["clients"]})
        mock.get("/api/config/dns/hosts").respond(json={"config": {"dns": {"hosts": RAW["hosts"]}}})
        mock.get("/api/config/dns/cnameRecords").respond(
            json={"config": {"dns": {"cnameRecords": RAW["cnameRecords"]}}}
        )
        yield mock


async def test_login_sends_password_and_sid(api):
    async with PiholeClient(CFG) as ph:
        await ph.group_ids()
    login = api.calls[0].request
    assert json.loads(login.content) == {"password": "pw"}
    get = next(c.request for c in api.calls if c.request.url.path == "/api/groups")
    assert get.headers["X-FTL-SID"] == "SID1"
    assert api.calls[-1].request.method == "DELETE"


async def test_logout_happens_even_when_body_raises(api):
    with pytest.raises(RuntimeError):
        async with PiholeClient(CFG):
            raise RuntimeError("boom")
    logout = [c for c in api.calls if c.request.method == "DELETE"]
    assert len(logout) == 1
    assert logout[0].request.headers["X-FTL-SID"] == "SID1"


async def test_bad_login_raises_pihole_error(api):
    api.post("/api/auth").respond(401, json={"error": {"message": "unauthorized"}})
    with pytest.raises(PiholeError, match="authentication failed"):
        async with PiholeClient(CFG):
            pass


def sudo(value) -> httpx.Response:
    return httpx.Response(200, json={"config": {"webserver": {"api": {"app_sudo": value}}}})


@pytest.mark.parametrize(
    "message,app_sudo,expected",
    [
        ("password correct", False, True),  # the main password can always write config
        ("app-password correct", True, True),
        ("app-password correct", False, False),
        ("app-password correct", "odd", None),  # Pi-hole didn't say: unknown, not a warning
    ],
)
async def test_config_writes_allowed(api, message, app_sudo, expected):
    api.post("/api/auth").respond(json={"session": {"valid": True, "sid": "S", "message": message}})
    api.get("/api/config/webserver/api/app_sudo").mock(return_value=sudo(app_sudo))
    async with PiholeClient(CFG) as ph:
        assert await ph.config_writes_allowed() is expected


async def test_config_writes_allowed_without_a_password(api):
    api.post("/api/auth").respond(json={"session": {"valid": True, "sid": None}})
    async with PiholeClient(CFG) as ph:
        assert await ph.config_writes_allowed() is True


async def test_blocklist_health_maps_status_and_dates(api):
    api.get("/api/lists").respond(
        json={
            "lists": [
                {
                    "address": "https://a.example/hosts.txt",
                    "type": "block",
                    "enabled": True,
                    "status": 3,
                    "date_updated": 1733600000,
                    "number": 100,
                },
                {"address": "https://b.example/allow.txt", "type": "allow", "enabled": False},
            ]
        }
    )
    async with PiholeClient(CFG) as ph:
        health = await ph.blocklist_health()
    assert health == [
        {
            "address": "https://a.example/hosts.txt",
            "type": "block",
            "enabled": True,
            "status": "failed, using the cached copy",
            "domains": 100,
            "updated": "2024-12-07T19:33:20+00:00",
        },
        {
            "address": "https://b.example/allow.txt",
            "type": "allow",
            "enabled": False,
            "status": "unknown",
            "domains": None,
            "updated": None,
        },
    ]


async def test_connection_error_is_unreachable(api):
    api.post("/api/auth").mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(InstanceUnreachable):
        async with PiholeClient(CFG):
            pass


async def test_5xx_is_unreachable(api):
    api.get("/api/groups").respond(503)
    with pytest.raises(InstanceUnreachable):
        async with PiholeClient(CFG) as ph:
            await ph.snapshot()


async def test_4xx_is_pihole_error_with_message(api):
    api.delete("/api/clients/1.2.3.4").respond(400, json={"error": {"message": "nope"}})
    with pytest.raises(PiholeError, match="400 nope"):
        async with PiholeClient(CFG) as ph:
            await ph.delete(Item(Setting.CLIENTS, ("1.2.3.4",), {"comment": "", "groups": []}))


async def test_snapshot_has_every_setting_with_group_names(api):
    async with PiholeClient(CFG) as ph:
        snap = await ph.snapshot()
    assert set(snap) == set(Setting)
    assert snap[Setting.CLIENTS][("192.168.50.0/24",)].fields["groups"] == ["kids"]


REGEX = r"(^|\.)ads\.example\.com$"


async def test_writes_hit_right_paths(api):
    routes = {
        "group_post": api.post("/api/groups").respond(201),
        "list_post": api.post("/api/lists", params={"type": "block"}).respond(201),
        "list_put": api.put("/api/lists/https%3A%2F%2Fa.example%2Fl.txt").respond(200),
        "domain_post": api.post("/api/domains/deny/regex").respond(201),
        "domain_del": api.delete(
            "/api/domains/deny/regex/%28%5E%7C%5C.%29ads%5C.example%5C.com%24"
        ).respond(204),
        "client_put": api.put("/api/clients/10.0.0.0%2F8").respond(200),
        "host_put": api.put("/api/config/dns/hosts/10.0.0.5%20nas.lan").respond(200),
        "host_del": api.delete("/api/config/dns/hosts/10.0.0.5%20nas.lan").respond(204),
        "cname_put": api.put("/api/config/dns/cnameRecords/a.lan%2Cnas.lan").respond(200),
    }
    groups = {"enabled": True, "comment": "", "groups": ["kids"]}
    async with PiholeClient(CFG) as ph:
        await ph.create(Item(Setting.GROUPS, ("new",), {"enabled": True, "comment": ""}))
        await ph.create(Item(Setting.BLOCKLISTS, ("https://a.example/l.txt", "block"), groups))
        await ph.update(Item(Setting.BLOCKLISTS, ("https://a.example/l.txt", "block"), groups))
        await ph.create(Item(Setting.DOMAINS, (REGEX, "deny", "regex"), groups))
        await ph.delete(Item(Setting.DOMAINS, (REGEX, "deny", "regex"), groups))
        await ph.update(Item(Setting.CLIENTS, ("10.0.0.0/8",), {"comment": "", "groups": []}))
        await ph.create(Item(Setting.LOCAL_DNS, ("10.0.0.5", "nas.lan"), {}))
        await ph.delete(Item(Setting.LOCAL_DNS, ("10.0.0.5", "nas.lan"), {}))
        await ph.create(Item(Setting.CNAMES, ("a.lan",), {"target": "nas.lan", "ttl": None}))
    for name, route in routes.items():
        assert route.called, name
    body = json.loads(routes["list_post"].calls[0].request.content)
    assert body == {
        "address": "https://a.example/l.txt",
        "enabled": True,
        "comment": "",
        "groups": [3],
    }
    put = json.loads(routes["list_put"].calls[0].request.content)
    assert put["type"] == "block"
    assert routes["list_put"].calls[0].request.url.params["type"] == "block"
    assert json.loads(routes["domain_post"].calls[0].request.content)["domain"] == REGEX


async def test_cname_update_replaces_stored_record(api):
    old = api.delete("/api/config/dns/cnameRecords/web.lan%2Cnas.lan%2C300").respond(204)
    new = api.put("/api/config/dns/cnameRecords/web.lan%2Cother.lan").respond(200)
    async with PiholeClient(CFG) as ph:
        await ph.update(Item(Setting.CNAMES, ("web.lan",), {"target": "other.lan", "ttl": None}))
    assert old.called and new.called


async def test_cname_write_waits_for_ftl_to_restart(api):
    # Answers while shutting down, then is unreachable, then back with its uptime reset.
    down = httpx.ConnectError("refused")
    info = api.get("/api/info/ftl").mock(side_effect=[ftl(5000), ftl(5100), down, down, ftl(300)])
    api.put("/api/config/dns/cnameRecords/a.lan%2Cnas.lan").respond(200)
    async with PiholeClient(CFG) as ph:
        await ph.create(Item(Setting.CNAMES, ("a.lan",), {"target": "nas.lan", "ttl": None}))
    assert info.call_count == 5


async def test_cname_write_warns_if_ftl_never_restarts(api, monkeypatch, caplog):
    monkeypatch.setattr(pihole, "RESTART_TIMEOUT", 0.3)
    uptimes = iter(range(5000, 10**6, 100))
    api.get("/api/info/ftl").mock(side_effect=lambda _: ftl(next(uptimes)))
    api.put("/api/config/dns/cnameRecords/a.lan%2Cnas.lan").respond(200)
    async with PiholeClient(CFG) as ph:
        await ph.create(Item(Setting.CNAMES, ("a.lan",), {"target": "nas.lan", "ttl": None}))
    assert "didn't restart" in caplog.text


async def test_cname_write_unreachable_if_ftl_never_returns(api, monkeypatch):
    monkeypatch.setattr(pihole, "RESTART_TIMEOUT", 0.3)
    api.get("/api/info/ftl").mock(side_effect=[ftl(5000), *[httpx.ConnectError("refused")] * 99])
    api.put("/api/config/dns/cnameRecords/a.lan%2Cnas.lan").respond(200)
    async with PiholeClient(CFG) as ph:
        with pytest.raises(InstanceUnreachable):
            await ph.create(Item(Setting.CNAMES, ("a.lan",), {"target": "nas.lan", "ttl": None}))


async def test_gravity_cut_off_by_a_restart_waits_for_it_to_finish(api):
    stamps = iter([100, 100, 200])  # before, gravity still running, then reloaded
    api.get("/api/stats/summary").mock(
        side_effect=lambda _: httpx.Response(200, json={"gravity": {"last_update": next(stamps)}})
    )
    api.post("/api/action/gravity").mock(side_effect=httpx.RemoteProtocolError("closed"))
    async with PiholeClient(CFG) as ph:
        await ph.run_gravity()  # finished in the background, so not a failure


async def test_default_group_delete_makes_no_request(api):
    async with PiholeClient(CFG) as ph:
        with pytest.raises(PiholeError, match="Default"):
            await ph.delete(Item(Setting.GROUPS, ("Default",), {"enabled": True, "comment": ""}))
    assert not [c for c in api.calls if c.request.url.path.startswith("/api/groups/")]


async def test_gravity_success_and_failure(api):
    ticks = iter(range(100))  # last_update moves on every read: FTL has loaded the new lists
    api.get("/api/stats/summary").mock(
        side_effect=lambda _: httpx.Response(200, json={"gravity": {"last_update": next(ticks)}})
    )
    route = api.post("/api/action/gravity")
    route.respond(200, text="[i] Building tree\n[✓] Done.\n")
    async with PiholeClient(CFG) as ph:
        await ph.run_gravity()
    route.respond(200, text="[i] Building tree\n[✗] Unable to build gravity\n")
    async with PiholeClient(CFG) as ph:
        with pytest.raises(PiholeError, match="gravity failed"):
            await ph.run_gravity()
    route.respond(500)
    async with PiholeClient(CFG) as ph:
        with pytest.raises(PiholeError):
            await ph.run_gravity()


async def test_gravity_waits_until_ftl_loads_the_new_lists(api, monkeypatch):
    stamps = iter([100, 100, 100, 200])  # before, then twice unchanged, then reloaded
    summary = api.get("/api/stats/summary").mock(
        side_effect=lambda _: httpx.Response(200, json={"gravity": {"last_update": next(stamps)}})
    )
    api.post("/api/action/gravity").respond(200, text="[✓] Done.\n")
    async with PiholeClient(CFG) as ph:
        await ph.run_gravity()
    assert summary.call_count == 4
    monkeypatch.setattr(pihole, "RESTART_TIMEOUT", 0.3)
    api.get("/api/stats/summary").respond(json={"gravity": {"last_update": 100}})
    async with PiholeClient(CFG) as ph:
        with pytest.raises(PiholeError, match="weren't loaded"):
            await ph.run_gravity()


async def test_gravity_right_after_an_ftl_restart_waits_for_a_real_reload(api):
    # FTL reports last_update 0 until its database thread first looks, and that first look
    # loads nothing. Seen as a change, it made Plumb return while FTL still wrote to the old
    # database, so the next write got a 2xx and was lost.
    stamps = iter([0, 0, 100, 100, 100, 200])  # just restarted, baseline, gravity, reload
    summary = api.get("/api/stats/summary").mock(
        side_effect=lambda _: httpx.Response(200, json={"gravity": {"last_update": next(stamps)}})
    )
    route = api.post("/api/action/gravity")
    route.respond(200, text="[✓] Done.\n")
    async with PiholeClient(CFG) as ph:
        await ph.run_gravity()
    assert summary.call_count == 6
    assert route.call_count == 1


async def test_pihole_without_password_works_without_sid(api):
    api.post("/api/auth").respond(
        json={"session": {"valid": True, "sid": None, "message": "no password set"}}
    )
    async with PiholeClient(CFG) as ph:
        await ph.group_ids()
    get = next(c.request for c in api.calls if c.request.url.path == "/api/groups")
    assert "X-FTL-SID" not in get.headers
    assert not [c for c in api.calls if c.request.method == "DELETE"]


async def test_no_configured_password_sends_empty_and_reports_it(api):
    api.post("/api/auth").respond(json={"session": {"valid": True, "sid": None}})
    async with PiholeClient(InstanceConfig(name="ph", url=BASE, password=None)) as ph:
        assert not ph.has_api_password
    auth = next(c.request for c in api.calls if c.request.url.path == "/api/auth")
    assert json.loads(auth.content) == {"password": ""}


async def test_delete_uses_the_text_pihole_stored(api):
    """Pi-hole matches a delete on the stored text, so case and spacing must be kept."""
    api.get("/api/config/dns/hosts").respond(
        json={"config": {"dns": {"hosts": ["10.0.0.5 NAS.Lan"]}}}
    )
    api.get("/api/config/dns/cnameRecords").respond(
        json={"config": {"dns": {"cnameRecords": ["Web.Lan,NAS.lan,300"]}}}
    )
    host = api.delete("/api/config/dns/hosts/10.0.0.5%20NAS.Lan").respond(204)
    cname = api.delete("/api/config/dns/cnameRecords/Web.Lan%2CNAS.lan%2C300").respond(204)
    new = api.put("/api/config/dns/cnameRecords/web.lan%2Cother.lan").respond(200)
    async with PiholeClient(CFG) as ph:
        await ph.delete(Item(Setting.LOCAL_DNS, ("10.0.0.5", "nas.lan"), {}))
        await ph.update(Item(Setting.CNAMES, ("web.lan",), {"target": "other.lan", "ttl": None}))
    assert host.called and cname.called and new.called
