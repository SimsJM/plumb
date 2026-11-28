import json
import re
import sqlite3

import pytest
from fakes import FakePihole, bl, fake_factory
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from plumb.config import AppConfig, ConfigError, InstanceConfig, NotificationsConfig
from plumb.history import HistoryStore
from plumb.main import create_app
from plumb.mcp_server import build_mcp
from plumb.notify import Notifier
from plumb.runner import Runner
from plumb.setup import InstanceStore, attach_stored_instances, try_connection

KEY = "k" * 32


def empty_config(tmp_path, auth="none") -> AppConfig:
    return AppConfig(
        secret_key=KEY, admin_password="admin", database=tmp_path / "plumb.db", auth=auth
    )


def inst(name, password="pw") -> InstanceConfig:  # noqa: S107 - test fixture
    return InstanceConfig(name=name, url=f"https://{name}", password=password)


def build(tmp_path, auth="none"):
    cfg = empty_config(tmp_path, auth)
    fakes = {n: FakePihole(n) for n in ("ph1", "ph2", "ph3")}
    fakes["ph1"].put(bl("https://a.example/list.txt"))
    runner = Runner(
        cfg, HistoryStore(cfg.database), Notifier(NotificationsConfig(), None), fake_factory(fakes)
    )
    client = TestClient(create_app(cfg, runner=runner, start_scheduler=False))
    return client, cfg, runner, fakes


def csrf(client):
    page = client.get("/setup").text
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def form(token, *sections, **extra):
    data = {"csrf_token": token, **extra}
    for i, (url, password) in enumerate(sections):
        data[f"url-{i}"] = url
        data[f"password-{i}"] = password
    return data


# -- store ---------------------------------------------------------------------------


def test_store_round_trip_encrypts_passwords(tmp_path):
    store = InstanceStore(tmp_path / "plumb.db", KEY)
    store.save([inst("ph1"), inst("ph2", password=None)])
    with sqlite3.connect(tmp_path / "plumb.db") as db:
        stored = json.loads(db.execute("SELECT data FROM instances WHERE pos = 0").fetchone()[0])
    assert stored["password"] not in (None, "pw") and stored["password"].startswith("gAAAA")
    primary, replica = store.load()
    assert primary.name == "ph1" and primary.password.get_secret_value() == "pw"
    assert replica.password is None  # no API password: stored as null, not encrypted


def test_changed_secret_key_prefills_setup(tmp_path):
    InstanceStore(tmp_path / "plumb.db", KEY).save([inst("ph1"), inst("ph2")])
    cfg = empty_config(tmp_path)
    prefill = attach_stored_instances(cfg, InstanceStore(cfg.database, "other" * 8))
    assert cfg.primary is None
    assert [p.name for p in prefill] == ["ph1", "ph2"]
    assert all(p.password is None for p in prefill)


def test_instances_in_both_sources_is_an_error(tmp_path):
    InstanceStore(tmp_path / "plumb.db", KEY).save([inst("ph1"), inst("ph2")])
    cfg = empty_config(tmp_path)
    cfg.primary, cfg.replicas = inst("yaml1"), [inst("yaml2")]
    with pytest.raises(ConfigError, match="both config.yml and the database"):
        attach_stored_instances(cfg, InstanceStore(cfg.database, KEY))


def test_stored_instances_load_at_startup(tmp_path):
    InstanceStore(tmp_path / "plumb.db", KEY).save([inst("ph1"), inst("ph2")])
    client, cfg, _, _ = build(tmp_path)
    assert cfg.primary.name == "ph1" and [r.name for r in cfg.replicas] == ["ph2"]
    assert client.get("/setup", follow_redirects=False).headers["location"] == "/"


# -- Test connection -----------------------------------------------------------------


async def test_try_connection_outcomes(tmp_path):
    fakes = {"ph1": FakePihole("ph1", bl("https://a.example/list.txt"))}
    ok = await try_connection(inst("ph1"), fake_factory(fakes))
    assert ok.ok and ("Blocklists", 1) in ok.counts and not ok.no_api_password

    fakes["ph1"].has_api_password = False
    assert (await try_connection(inst("ph1"), fake_factory(fakes))).no_api_password

    fakes["ph1"].unreachable = True
    down = await try_connection(inst("ph1"), fake_factory(fakes))
    assert not down.ok and "didn't answer" in down.message


async def test_try_connection_explains_auth_failure():
    from plumb.pihole import PiholeError

    class Rejects:
        def __init__(self, cfg):
            pass

        async def __aenter__(self):
            raise PiholeError("ph1: authentication failed")

        async def __aexit__(self, *exc):
            pass

    assert "rejected the password" in (await try_connection(inst("ph1"), Rejects)).message
    blank = await try_connection(inst("ph1", password=None), Rejects)
    assert "needs a password" in blank.message


# -- pages ---------------------------------------------------------------------------


def test_every_page_leads_to_setup(tmp_path):
    client, *_ = build(tmp_path)
    for path in ("/", "/history", "/replicas/ph2"):
        assert client.get(path, follow_redirects=False).headers["location"] == "/setup"
    r = client.get("/", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.headers["HX-Redirect"] == "/setup"
    assert client.get("/healthz").status_code == 200
    page = client.get("/setup").text
    assert "Primary" in page and 'name="url-1"' in page


def test_setup_needs_login(tmp_path):
    client, *_ = build(tmp_path, auth="builtin")
    assert client.get("/setup", follow_redirects=False).headers["location"] == "/login"


def test_test_connection_endpoint(tmp_path):
    client, *_ = build(tmp_path)
    token = csrf(client)
    data = form(token, ("https://ph1", "pw"), ("https://ph2", "pw"), test="0")
    r = client.post("/setup/test", data=data)
    assert "data-passed" in r.text and "1 Blocklists" in r.text
    bad = form(token, ("http://ph1", "pw"), test="0")
    assert "Allow insecure HTTP" in client.post("/setup/test", data=bad).text
    assert client.post("/setup/test", data=form(token, ("https://ph1", ""))).status_code == 400


def test_finish_saves_checks_and_goes_home(tmp_path):
    client, cfg, runner, _ = build(tmp_path)
    data = form(csrf(client), ("https://ph1", "pw"), ("https://ph2", ""))
    r = client.post("/setup", data=data, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert cfg.primary.name == "ph1" and cfg.replicas[0].password is None
    assert runner.latest is not None  # the first Check ran
    assert [i.name for i in InstanceStore(cfg.database, KEY).load()] == ["ph1", "ph2"]
    assert client.get("/").status_code == 200


def test_finish_retests_and_saves_nothing_on_failure(tmp_path):
    client, cfg, _, fakes = build(tmp_path)
    fakes["ph2"].unreachable = True
    data = form(csrf(client), ("https://ph1", "pw"), ("https://ph2", "pw"))
    r = client.post("/setup", data=data)
    assert "Nothing was saved" in r.text and "ph2 didn&#39;t answer" in r.text
    assert cfg.primary is None
    assert not InstanceStore(cfg.database, KEY).has_any()


def test_default_names_keep_the_port(tmp_path):
    client, cfg, _, fakes = build(tmp_path)
    fakes["ph1:8443"], fakes["ph1:9443"] = FakePihole("a"), FakePihole("b")
    data = form(csrf(client), ("https://ph1:8443", "pw"), ("https://ph1:9443/", "pw"))
    assert client.post("/setup", data=data, follow_redirects=False).status_code == 303
    assert [i.name for i in cfg.instances] == ["ph1:8443", "ph1:9443"]


def test_finish_rejects_duplicates_and_missing_replica(tmp_path):
    client, cfg, *_ = build(tmp_path)
    token = csrf(client)
    dupe = form(token, ("https://ph1", "pw"), ("https://ph1/", "pw"))
    dupe["name-1"] = "other"
    assert "already uses https://ph1" in client.post("/setup", data=dupe).text
    lonely = form(token, ("https://ph1", "pw"))
    assert "at least one Replica" in client.post("/setup", data=lonely).text
    assert cfg.primary is None


async def test_mcp_says_setup_is_needed(tmp_path):
    cfg = empty_config(tmp_path)
    runner = Runner(cfg, HistoryStore(cfg.database), Notifier(NotificationsConfig(), None))
    mcp = build_mcp(cfg, runner)
    for tool, args in (("get_status", {}), ("list_drift", {"replica": "ph2"})):
        with pytest.raises(ToolError, match="isn't set up yet"):
            await mcp.call_tool(tool, args)
