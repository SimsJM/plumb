import asyncio
import json
import re
import sqlite3

import pytest
from fakes import FakePihole, bl, fake_factory
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from plumb.config import AppConfig, ConfigError, InstanceConfig, NotificationsConfig
from plumb.history import HistoryStore
from plumb.items import Item, Setting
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


def test_stored_instances_win_over_config_yml(tmp_path):
    InstanceStore(tmp_path / "plumb.db", KEY).save([inst("ph1"), inst("ph2")])
    cfg = empty_config(tmp_path)
    cfg.primary, cfg.replicas = inst("yaml1"), [inst("yaml2")]
    assert attach_stored_instances(cfg, InstanceStore(cfg.database, KEY)) is None
    assert [i.name for i in cfg.instances] == ["ph1", "ph2"]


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
    from plumb.pihole import LoginFailed

    class Rejects:
        def __init__(self, cfg):
            pass

        async def __aenter__(self):
            raise LoginFailed("ph1: authentication failed")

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


def test_test_connection_warns_when_app_sudo_is_off(tmp_path):
    client, _, _, fakes = build(tmp_path)
    fakes["ph2"].app_sudo = False
    data = form(csrf(client), ("https://ph1", "pw1"), ("https://ph2", "pw2"), test="1")
    result = client.post("/setup/test", data=data).text
    assert "data-passed" in result and "app_sudo is off" in result
    data["test"] = "0"
    assert "app_sudo is off" not in client.post("/setup/test", data=data).text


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


# -- Managing Instances --------------------------------------------------------------


def set_up(tmp_path):
    client, cfg, runner, fakes = build(tmp_path)
    data = form(csrf(client), ("https://ph1", "pw1"), ("https://ph2", "pw2"))
    assert client.post("/setup", data=data, follow_redirects=False).status_code == 303
    return client, cfg, runner, fakes


def page_csrf(client):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get("/").text).group(1)


def stored(cfg):
    return InstanceStore(cfg.database, KEY).load()


def test_setup_lands_on_dashboard_with_first_check_results(tmp_path):
    client, *_ = set_up(tmp_path)
    page = client.get("/").text
    assert "Setup is done. First Check:" in page and "ph2 has 1 Drift" in page
    assert "Setup is done" not in client.get("/").text  # shown once


def test_add_replica_tests_saves_and_checks(tmp_path):
    client, cfg, runner, fakes = set_up(tmp_path)
    token = page_csrf(client)
    data = {"csrf_token": token, "url-1": "https://ph3", "password-1": "pw3"}
    assert "data-passed" in client.post("/instances/test", data=data).text
    r = client.post("/instances", data=data)
    assert r.headers["HX-Redirect"] == "/"
    assert [i.name for i in stored(cfg)] == ["ph1", "ph2", "ph3"]
    assert "ph3" in runner.latest.statuses  # the Check ran with it
    assert "Added ph3. First Check:" in client.get("/").text

    fakes["ph4"] = FakePihole("ph4")
    fakes["ph4"].unreachable = True
    bad = {"csrf_token": token, "url-1": "https://ph4", "password-1": "pw"}
    assert "didn&#39;t answer" in client.post("/instances", data=bad).text
    dupe = {"csrf_token": token, "url-1": "https://ph2/", "name-1": "other"}
    assert "already uses https://ph2" in client.post("/instances", data=dupe).text
    assert len(stored(cfg)) == 3


def test_edit_keeps_name_and_password_unless_url_changes(tmp_path):
    client, cfg, *_ = set_up(tmp_path)
    token = page_csrf(client)
    data = {
        "csrf_token": token,
        "edit": "ph2",
        "url-1": "https://ph2",
        "name-1": "renamed",
        "skip_verify-1": "1",
    }
    assert client.post("/instances", data=data).headers["HX-Redirect"] == "/"
    ph2 = stored(cfg)[1]
    assert ph2.name == "ph2" and ph2.password.get_secret_value() == "pw2" and not ph2.verify_tls

    moved = {"csrf_token": token, "edit": "ph2", "url-1": "https://ph3"}
    assert "enter the app password again" in client.post("/instances", data=moved).text
    assert stored(cfg)[1].url == "https://ph2"


def test_make_primary_swaps(tmp_path):
    client, cfg, *_ = set_up(tmp_path)
    page = client.get("/").text
    assert "ph2 has 1 Drift. After the change" in page  # the confirm step warns
    r = client.post(
        "/instances/ph2/primary", data={"csrf_token": page_csrf(client)}, follow_redirects=False
    )
    assert r.status_code == 303
    assert [i.name for i in stored(cfg)] == ["ph2", "ph1"] == [i.name for i in cfg.instances]
    assert "ph2 is now the Primary, and ph1 is a Replica." in client.get("/").text


def test_remove_keeps_one_primary_and_one_replica(tmp_path):
    client, cfg, *_ = set_up(tmp_path)
    token = page_csrf(client)
    assert client.post("/instances/ph2/remove", data={"csrf_token": token}).status_code == 409
    assert client.post("/instances/ph1/remove", data={"csrf_token": token}).status_code == 409
    client.post("/instances", data={"csrf_token": token, "url-1": "https://ph3"})
    r = client.post("/instances/ph2/remove", data={"csrf_token": token}, follow_redirects=False)
    assert r.status_code == 303
    assert [i.name for i in stored(cfg)] == ["ph1", "ph3"]
    assert "Removed ph2. Its History is kept." in client.get("/").text
    assert client.get("/history").status_code == 200


def changes(runner):
    rows, _ = runner.history.timeline(action="settings")
    return [(r.instance, r.change, r.before, r.after) for r in reversed(rows)]


def test_instance_edits_are_recorded_in_history(tmp_path):
    client, cfg, runner, fakes = set_up(tmp_path)
    token = page_csrf(client)
    client.post("/instances", data={"csrf_token": token, "url-1": "https://ph3", "password-1": "p"})
    edit = {
        "csrf_token": token,
        "edit": "ph2",
        "url-1": "https://ph2",
        "password-1": "new-pw",
        "skip_verify-1": "1",
        "auto_revert-1": "1",
    }
    client.post("/instances", data=edit)
    client.post("/instances/ph2/primary", data={"csrf_token": token})
    client.post("/instances/ph3/remove", data={"csrf_token": token})
    assert changes(runner) == [
        ("ph3", "Replica added", None, "https://ph3"),
        ("ph2", "Verify TLS certificate", "on", "off"),
        ("ph2", "App password", None, "changed"),
        ("ph2", "auto_revert_on", None, None),
        ("", "Primary", "ph1", "ph2"),
        ("ph2", "auto_revert_off", None, None),  # a Primary can't Auto-revert
        ("ph3", "Replica removed", "https://ph3", None),
    ]
    page = client.get("/history?action=settings").text
    assert "new-pw" not in page and "ph1 → ph2" in page and "None" not in page


def test_moving_instances_is_recorded(tmp_path):
    client, _ = yaml_client(tmp_path)
    client.post("/instances/move", data={"csrf_token": page_csrf(client)})
    page = client.get("/history?action=settings").text
    assert "Instances managed in the UI" in page and "config.yml → 2 Instances" in page


def test_instances_from_config_yml_are_read_only(tmp_path):
    cfg = empty_config(tmp_path)
    cfg.primary, cfg.replicas = inst("ph1"), [inst("ph2")]
    fakes = {n: FakePihole(n) for n in ("ph1", "ph2")}
    runner = Runner(
        cfg, HistoryStore(cfg.database), Notifier(NotificationsConfig(), None), fake_factory(fakes)
    )
    client = TestClient(create_app(cfg, runner=runner, start_scheduler=False))
    page = client.get("/").text
    assert "set in <code>config.yml</code>" in page and "Add Replica" not in page
    token = page_csrf(client)
    assert client.post("/instances/ph2/primary", data={"csrf_token": token}).status_code == 409


def yaml_client(tmp_path):
    cfg = empty_config(tmp_path)
    cfg.primary, cfg.replicas = inst("ph1", "pw1"), [inst("ph2", "pw2")]
    fakes = {n: FakePihole(n) for n in ("ph1", "ph2")}
    runner = Runner(
        cfg, HistoryStore(cfg.database), Notifier(NotificationsConfig(), None), fake_factory(fakes)
    )
    return TestClient(create_app(cfg, runner=runner, start_scheduler=False)), cfg


def test_move_copies_config_yml_instances_with_passwords(tmp_path):
    client, cfg = yaml_client(tmp_path)
    assert "Manage these in the UI" in client.get("/").text
    page = client.post("/instances/move", data={"csrf_token": page_csrf(client)}).text
    saved = stored(cfg)
    assert [i.name for i in saved] == ["ph1", "ph2"]
    assert [i.password.get_secret_value() for i in saved] == ["pw1", "pw2"]
    assert "Your Instances are now managed here." in page and "Add Replica" in page
    assert "ignores the ones in <code>config.yml</code>" in page
    assert client.post("/instances/move", data={"csrf_token": page_csrf(client)}).status_code == 409


def test_after_the_move_a_restart_uses_the_stored_instances(tmp_path):
    client, cfg = yaml_client(tmp_path)
    client.post("/instances/move", data={"csrf_token": page_csrf(client)})
    InstanceStore(cfg.database, KEY).save([inst("ph1"), inst("ph2"), inst("ph3")])
    restarted, cfg2 = yaml_client(tmp_path)  # config.yml still lists ph1 and ph2
    assert [i.name for i in cfg2.instances] == ["ph1", "ph2", "ph3"]
    page = restarted.get("/").text
    assert "ignores the ones in <code>config.yml</code>" in page and "Add Replica" in page


def test_auto_revert_checkbox_is_stored_per_replica(tmp_path):
    client, cfg, runner, fakes = build(tmp_path)
    page = client.get("/setup").text
    assert 'name="auto_revert-1"' in page and 'name="auto_revert-0"' not in page
    data = form(csrf(client), ("https://ph1", "pw1"), ("https://ph2", "pw2"))
    data["auto_revert-0"] = data["auto_revert-1"] = "1"  # a forged one for the Primary is ignored
    assert client.post("/setup", data=data, follow_redirects=False).status_code == 303
    primary, ph2 = stored(cfg)
    assert ph2.auto_revert and not primary.auto_revert
    # the first Check after Setup Auto-reverted ph2 with actor auto
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("https://a.example/list.txt", "block"))
    assert [e.actor for e in runner.history.list()] == ["auto"]
    assert "<strong>Auto-revert:</strong> On" in client.get("/").text
    assert "<strong>Auto-revert:</strong> On" in client.get("/replicas/ph2").text


def set_up_off(tmp_path):
    """Set up with Auto-revert off, so ph2 has 1 Drift (a blocklist missing)."""
    client, cfg, runner, fakes = build(tmp_path)
    data = form(csrf(client), ("https://ph1", "pw1"), ("https://ph2", "pw2"))
    client.post("/setup", data=data)
    return client, cfg, runner, fakes


def test_turning_auto_revert_on_reviews_the_drift_then_reverts_it(tmp_path):
    client, cfg, runner, fakes = set_up_off(tmp_path)
    page = client.get("/replicas/ph2").text
    assert "Auto-revert will make this write on ph2 now" in page
    assert "Turn on and Revert 1 Item" in page
    card = client.get("/").text
    assert 'href="/replicas/ph2#auto-revert"' in card  # the card sends you to the review
    client.post(
        "/auto-revert/ph2",
        data={"csrf_token": page_csrf(client), "auto_revert": "on"},
        headers={"referer": "http://testserver/replicas/ph2"},
    )
    assert stored(cfg)[1].auto_revert and cfg.instance("ph2").auto_revert
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("https://a.example/list.txt", "block"))
    history = client.get("/history").text
    assert "Setting change" in history and "off → on" in history


def test_turning_auto_revert_on_says_cname_writes_restart_dns(tmp_path):
    client, cfg, runner, fakes = set_up_off(tmp_path)
    fakes["ph1"].put(Item(Setting.CNAMES, ("nas.lan",), {"target": "storage.lan", "ttl": None}))
    asyncio.run(runner.check())
    assert "CNAME writes restart ph2&#39;s DNS" in client.get("/replicas/ph2").text


def test_turning_auto_revert_off_is_one_click_and_recorded(tmp_path):
    client, cfg, runner, _ = set_up_off(tmp_path)
    token = page_csrf(client)
    for value in ("on", "off", "off"):  # the repeated off changes nothing and records nothing
        client.post("/auto-revert/ph2", data={"csrf_token": token, "auto_revert": value})
    assert not cfg.instance("ph2").auto_revert
    rows, total = runner.history.timeline(action="settings")
    assert [r.change for r in rows] == ["auto_revert_off", "auto_revert_on"] and total == 2
    assert runner.history.timeline(action="revert")[1] == 1  # the Revert from turning it on
    assert runner.history.timeline(setting=Setting.BLOCKLISTS)[1] == 1  # filters skip changes


def test_auto_revert_switch_needs_ui_managed_instances(tmp_path):
    client, _ = yaml_client(tmp_path)
    assert "To switch it here, choose Manage these in the UI" in client.get("/replicas/ph2").text
    r = client.post("/auto-revert/ph2", data={"csrf_token": page_csrf(client), "auto_revert": "on"})
    assert r.status_code == 409


def test_make_primary_turns_auto_revert_off(tmp_path):
    client, cfg, *_ = build(tmp_path)
    data = form(csrf(client), ("https://ph1", "pw1"), ("https://ph2", "pw2"))
    data["auto_revert-1"] = "1"
    client.post("/setup", data=data)
    client.post("/instances/ph2/primary", data={"csrf_token": page_csrf(client)})
    assert [(i.name, i.auto_revert) for i in stored(cfg)] == [("ph2", False), ("ph1", False)]


# -- Instance names that would break links ------------------------------------------------


def test_setup_shows_a_bad_name_as_a_form_error(tmp_path):
    client, cfg, *_ = build(tmp_path)
    token = csrf(client)
    data = form(token, ("https://ph1", "pw"), ("https://ph2", "pw"))
    data["name-1"] = "Pi/hole #2"
    page = client.post("/setup", data=data)
    assert page.status_code == 200 and "can&#39;t contain # /" in page.text
    assert cfg.primary is None
    test = client.post("/setup/test", data={**data, "test": "1"})
    assert test.status_code == 200 and "Pi/hole #2" in test.text


def test_add_instance_with_a_bad_name_shows_the_error(tmp_path):
    client, cfg, *_ = set_up(tmp_path)
    data = {"csrf_token": page_csrf(client), "url-1": "https://ph3", "name-1": "ph?3"}
    r = client.post("/instances", data=data)
    assert r.status_code == 200 and "can&#39;t contain ?" in r.text
    assert len(stored(cfg)) == 2


def test_stored_bad_name_stops_startup_with_the_fix(tmp_path):
    store = InstanceStore(tmp_path / "plumb.db", KEY)
    store.save([inst("ph1"), inst("ph2")])
    with sqlite3.connect(tmp_path / "plumb.db") as db:
        db.execute("UPDATE instances SET data = replace(data, 'ph2', 'ph/2') WHERE pos = 1")
    with pytest.raises(ConfigError, match=r"ph/2.*previous Plumb version.*Edit"):
        attach_stored_instances(empty_config(tmp_path), store)
