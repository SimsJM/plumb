import asyncio
import re
import sqlite3
from types import SimpleNamespace

import pytest
from fakes import FakePihole, fake_factory, make_config
from fastapi.testclient import TestClient

from plumb import updates
from plumb.config import NotificationsConfig
from plumb.history import HistoryStore
from plumb.main import create_app
from plumb.notify import Notifier
from plumb.runner import Runner
from plumb.settings import SettingsStore, changes, current

KEY = "k" * 32


def build(tmp_path, **cfg_kw):
    cfg = make_config(tmp_path, auth="none", **cfg_kw)
    sent = []
    notifier = Notifier(NotificationsConfig(), None, send=lambda t, b: sent.append((t, b)))
    notifier.sent = sent  # the tests read what was sent
    runner = Runner(
        cfg,
        HistoryStore(cfg.database),
        notifier,
        fake_factory({n: FakePihole(n) for n in ("ph1", "ph2")}),
    )
    return TestClient(create_app(cfg, runner=runner, start_scheduler=False)), cfg, runner


def token(client):
    page = client.get("/settings").text
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def form(client, **fields):
    data = {
        "csrf_token": token(client),
        "check_interval_seconds": "300",
        **{f"event_{e}": "1" for e in NotificationsConfig().events.model_dump()},
    }
    data.update(fields)
    return data


def test_changes_name_what_changed_and_hide_urls(tmp_path):
    cfg = make_config(tmp_path)
    old = current(cfg)
    new = current(cfg)
    new["check_interval_seconds"] = 120
    new["notifications"]["urls"] = ["tgram://secret-token/123"]
    new["notifications"]["events"]["drift_cleared"] = False
    assert changes(old, new) == [
        ("Check interval", "300 s", "120 s"),
        ("Notification URLs", "0 set", "1 set"),
        ("Notify drift_cleared", "on", "off"),
    ]


def test_store_encrypts_notification_urls(tmp_path):
    store = SettingsStore(tmp_path / "p.db", KEY)
    values = current(make_config(tmp_path))
    values["notifications"]["urls"] = ["tgram://secret-token/123"]
    store.save(values)
    raw = sqlite3.connect(tmp_path / "p.db").execute("SELECT data FROM settings").fetchone()[0]
    assert "secret-token" not in raw
    assert store.load()["notifications"]["urls"] == ["tgram://secret-token/123"]
    assert SettingsStore(tmp_path / "p.db", "other" * 8).load()["notifications"]["urls"] == []


def test_old_setting_changes_table_is_widened_keeping_rows(tmp_path):
    db = sqlite3.connect(tmp_path / "h.db")
    db.execute(
        "CREATE TABLE setting_changes (id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT"
        " NULL, instance TEXT NOT NULL, change TEXT NOT NULL CHECK (change IN"
        " ('auto_revert_on','auto_revert_off')))"
    )
    db.execute(
        "INSERT INTO setting_changes VALUES (1, '2026-12-01T00:00:00+00:00', 'admin', 'ph2',"
        " 'auto_revert_on')"
    )
    db.commit()
    db.close()
    store = HistoryStore(tmp_path / "h.db")
    rows, total = store.timeline()
    assert total == 1 and rows[0].change == "auto_revert_on"
    HistoryStore(tmp_path / "h.db")  # opening again doesn't migrate twice


def test_save_applies_now_and_records_history(tmp_path):
    client, cfg, runner = build(tmp_path)
    page = client.get("/settings").text
    assert "Save settings" in page and "Manage these here" not in page
    data = form(client, check_interval_seconds="120", notification_urls="json://a\njson://b")
    del data["event_drift_cleared"]
    page = client.post("/settings", data=data).text
    assert "Saved." in page
    assert cfg.check_interval_seconds == 120 and cfg.notifications.urls == ["json://a", "json://b"]
    assert not cfg.notifications.events.drift_cleared
    assert runner.notifier.cfg.urls == ["json://a", "json://b"]  # the notifier uses them now
    history = client.get("/history?action=settings").text
    assert "300 s → 120 s" in history and "0 set → 2 set" in history and "json://a" not in history
    client.post("/settings", data=form(client, check_interval_seconds="120"))
    assert cfg.notifications.urls == ["json://a", "json://b"]  # blank keeps them
    client.post("/settings", data=form(client, check_interval_seconds="120", remove_urls="1"))
    assert cfg.notifications.urls == []


def test_save_rejects_a_bad_interval_or_url(tmp_path):
    client, cfg, _ = build(tmp_path)
    r = client.post("/settings", data=form(client, check_interval_seconds="5"))
    assert r.status_code == 400 and "at least 30" in r.text
    r = client.post("/settings", data=form(client, public_url="plumb.lan"))
    assert r.status_code == 400 and cfg.check_interval_seconds == 300


def test_config_yml_settings_move_then_win_after_restart(tmp_path):
    client, cfg, _ = build(tmp_path, check_interval_seconds=600)
    page = client.get("/settings").text
    assert "Manage these here" in page and "Save settings" not in page
    assert client.post("/settings", data=form(client)).status_code == 409
    client.post("/settings/move", data={"csrf_token": token(client)})
    client.post("/settings", data=form(client, check_interval_seconds="60"))
    restarted, cfg2, _ = build(tmp_path, check_interval_seconds=600)  # config.yml unchanged
    assert cfg2.check_interval_seconds == 60
    assert "ignores check_interval_seconds" in restarted.get("/settings").text


@pytest.mark.parametrize("on", [False, True])
async def test_update_watcher_reads_the_switch_each_pass(monkeypatch, on):
    async def latest():
        return {"version": "9.9.9", "url": "x"}

    monkeypatch.setattr(updates, "latest_update", latest)
    state = SimpleNamespace(cfg=SimpleNamespace(check_for_updates=on), update="stale")
    task = asyncio.create_task(updates.watch_for_updates(state))
    await asyncio.sleep(0.01)
    task.cancel()
    assert state.update == ({"version": "9.9.9", "url": "x"} if on else None)


def test_test_notification_sends_to_saved_urls(tmp_path):
    client, _, runner = build(tmp_path)
    client.post("/settings", data=form(client, notification_urls="json://a"))
    page = client.post("/settings/test", data={"csrf_token": token(client)}).text
    assert "Sent." in page
    assert runner.notifier.sent[-1][0] == "Plumb: test notification"


def test_test_notification_is_hidden_while_config_yml_sets_settings(tmp_path):
    client, _, _ = build(tmp_path, check_interval_seconds=600)
    assert "Send a test notification" not in client.get("/settings").text


def old_rows(runner, days_ago: int, n: int = 1):
    from datetime import UTC, datetime, timedelta

    from plumb.history import SettingChange

    at = datetime.now(UTC) - timedelta(days=days_ago)
    for _ in range(n):
        runner.history.record_change(SettingChange(None, at, "admin", "ph2", "auto_revert_on"))


def test_prune_deletes_older_rows_once_a_day(tmp_path):
    from datetime import UTC, datetime, timedelta

    _, cfg, runner = build(tmp_path)
    old_rows(runner, 40, 2)
    old_rows(runner, 5)
    assert runner.prune_history() == 0  # forever by default
    cfg.history_retention_days = 30
    now = datetime.now(UTC)
    assert runner.history.older_than(now - timedelta(days=30)) == 2
    assert runner.prune_history(now) == 2
    old_rows(runner, 40)
    assert runner.prune_history(now + timedelta(hours=1)) == 0  # not again the same day
    assert runner.prune_history(now + timedelta(days=1)) == 1


def test_retention_asks_before_deleting_then_records(tmp_path):
    client, cfg, runner = build(tmp_path)
    old_rows(runner, 40, 3)
    data = {"csrf_token": token(client), "history_retention_days": "30"}
    page = client.post("/settings/retention", data=data).text
    assert "deletes 3 older rows now" in page and cfg.history_retention_days is None
    page = client.post("/settings/retention", data={**data, "confirm": "1"}).text
    assert "Deleted 3 older History rows." in page and cfg.history_retention_days == 30
    history = client.get("/history").text
    assert "forever → 30 days" in history and "kept for 30 days" in history
    client.post("/settings", data=form(client))  # the main form keeps retention as it is
    assert cfg.history_retention_days == 30
    client.post("/settings/retention", data={"csrf_token": token(client)})  # blank: forever
    assert cfg.history_retention_days is None


def test_retention_rejects_zero_and_config_yml(tmp_path):
    client, _, _ = build(tmp_path)
    r = client.post(
        "/settings/retention", data={"csrf_token": token(client), "history_retention_days": "0"}
    )
    assert r.status_code == 400
    yaml_client, _, _ = build(tmp_path / "y", check_interval_seconds=600)
    r = yaml_client.post("/settings/retention", data={"csrf_token": token(yaml_client)})
    assert r.status_code == 409
