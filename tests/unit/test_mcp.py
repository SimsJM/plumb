import asyncio
import json
from datetime import UTC, datetime

import pytest
from fakes import FakePihole, bl, dom, fake_factory, make_config
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import SecretStr

from plumb.config import McpConfig, NotificationsConfig
from plumb.history import HistoryStore, SettingChange
from plumb.items import Setting
from plumb.main import create_app
from plumb.mcp_server import build_mcp
from plumb.notify import Notifier
from plumb.runner import Runner

TOKEN = "t" * 32
KEY = ("x.com", "deny", "exact")


def build(tmp_path, allow_writes=False, token=TOKEN):
    cfg = make_config(
        tmp_path,
        replicas=("ph2", "ph3"),
        auth="none",
        mcp=McpConfig(allow_writes=allow_writes),
        mcp_token=token,
    )
    fakes = {n: FakePihole(n) for n in ("ph1", "ph2", "ph3")}
    runner = Runner(
        cfg,
        HistoryStore(tmp_path / "h.db"),
        Notifier(NotificationsConfig(), None),
        fake_factory(fakes),
    )
    return cfg, runner, fakes


async def call(mcp, name, **args):
    result = await mcp.call_tool(name, args)
    assert not result.is_error, result.content
    return result.structured_content


async def tool_names(mcp):
    return {t.name for t in await mcp.list_tools()}


async def test_read_only_by_default(tmp_path):
    cfg, runner, _ = build(tmp_path)
    mcp = build_mcp(cfg, runner)
    assert await tool_names(mcp) == {
        "get_status",
        "run_check",
        "list_drift",
        "list_history",
        "blocklist_health",
    }
    tools = {t.name: t for t in await mcp.list_tools()}
    assert tools["list_drift"].annotations.read_only_hint is True
    assert tools["blocklist_health"].annotations.read_only_hint is True


async def test_blocklist_health_for_all_instances(tmp_path):
    cfg, runner, fakes = build(tmp_path)
    fakes["ph2"].health = [{"address": "https://x", "status": "updated"}]
    out = await call(build_mcp(cfg, runner), "blocklist_health")
    assert set(out["instances"]) == {"ph1", "ph2", "ph3"}
    assert out["instances"]["ph2"] == [{"address": "https://x", "status": "updated"}]
    assert out["instances"]["ph1"] == []


async def test_blocklist_health_for_one_instance(tmp_path):
    cfg, runner, fakes = build(tmp_path)
    fakes["ph3"].health = [{"address": "https://y", "status": "failed, no copy"}]
    out = await call(build_mcp(cfg, runner), "blocklist_health", instance="ph3")
    assert out == {"instances": {"ph3": [{"address": "https://y", "status": "failed, no copy"}]}}


async def test_blocklist_health_unknown_instance_is_a_tool_error(tmp_path):
    cfg, runner, _ = build(tmp_path)
    with pytest.raises(ToolError, match="There's no Instance called nope"):
        await build_mcp(cfg, runner).call_tool("blocklist_health", {"instance": "nope"})


async def test_blocklist_health_unreachable_instance_does_not_stop_others(tmp_path):
    cfg, runner, fakes = build(tmp_path)
    fakes["ph2"].unreachable = True
    fakes["ph3"].health = [{"address": "https://z"}]
    out = await call(build_mcp(cfg, runner), "blocklist_health")
    assert "error" in out["instances"]["ph2"]
    assert out["instances"]["ph3"] == [{"address": "https://z"}]


async def test_writes_appear_when_allowed(tmp_path):
    cfg, runner, _ = build(tmp_path, allow_writes=True)
    mcp = build_mcp(cfg, runner)
    names = await tool_names(mcp)
    assert {"revert", "promote", "undo"} <= names
    tools = {t.name: t for t in await mcp.list_tools()}
    assert tools["promote"].annotations.destructive_hint is True


async def test_status_check_and_drift(tmp_path):
    cfg, runner, fakes = build(tmp_path)
    mcp = build_mcp(cfg, runner)
    before = await call(mcp, "get_status")
    assert before["last_check_at"] is None and before["writes_enabled"] is False
    fakes["ph1"].put(dom("x.com"))
    fakes["ph3"].put(dom("x.com"))
    status = await call(mcp, "run_check")
    by_name = {i["name"]: i for i in status["instances"]}
    assert by_name["ph1"]["role"] == "Primary" and by_name["ph2"]["status"] == "drift"
    assert by_name["ph2"]["drift_count"] == 1 and by_name["ph3"]["status"] == "ok"
    drift = await call(mcp, "list_drift", replica="ph2")
    entry = drift["drift"][0]
    assert entry["kind"] == "missing" and entry["replica"] is None
    assert entry["item"] == "x.com · deny exact" and entry["can_promote"] is True
    assert entry["drift_id"] == 'domains|["x.com", "deny", "exact"]'


async def test_unknown_replica_is_a_tool_error(tmp_path):
    cfg, runner, _ = build(tmp_path)
    with pytest.raises(ToolError, match="no Replica called 'ph1'"):
        await build_mcp(cfg, runner).call_tool("list_drift", {"replica": "ph1"})


async def test_revert_promote_undo_as_agent(tmp_path):
    cfg, runner, fakes = build(tmp_path, allow_writes=True)
    mcp = build_mcp(cfg, runner)
    fakes["ph1"].put(dom("x.com"))
    fakes["ph2"].put(bl("extra"))
    await call(mcp, "run_check")
    ids = {
        d["item"]: d["drift_id"] for d in (await call(mcp, "list_drift", replica="ph2"))["drift"]
    }

    out = await call(mcp, "revert", replica="ph2", drift_ids=[ids["x.com · deny exact"]])
    assert out["results"][0]["ok"] and out["results"][0]["message"] == "Reverted ph2"
    assert fakes["ph2"].get(Setting.DOMAINS, KEY) is not None

    out = await call(mcp, "promote", replica="ph2", drift_ids=[ids["extra · block"]])
    assert out["results"][0]["message"] == "Promoted to Primary"

    history = (await call(mcp, "list_history"))["entries"]
    assert {e["actor"] for e in history} == {"agent"}
    promote = next(e for e in history if e["action"] == "promote")
    undone = await call(mcp, "undo", entry_id=promote["id"])
    assert undone["ok"] and fakes["ph1"].get(Setting.BLOCKLISTS, ("extra", "block")) is None


async def test_promote_conflict_refused_for_agent(tmp_path):
    cfg, runner, fakes = build(tmp_path, allow_writes=True)
    mcp = build_mcp(cfg, runner)
    fakes["ph2"].put(dom("x.com"))
    fakes["ph3"].put(dom("x.com", comment="other"))
    await call(mcp, "run_check")
    drift = (await call(mcp, "list_drift", replica="ph2"))["drift"][0]
    assert drift["conflict"] and not drift["can_promote"]
    out = await call(mcp, "promote", replica="ph2", drift_ids=[drift["drift_id"]])
    assert not out["results"][0]["ok"] and "Conflict" in out["results"][0]["message"]
    assert fakes["ph1"].get(Setting.DOMAINS, KEY) is None


async def test_bad_drift_id_is_rejected(tmp_path):
    cfg, runner, _ = build(tmp_path, allow_writes=True)
    mcp = build_mcp(cfg, runner)
    for bad in (["nonsense"], ['domains|{"a": 1}'], []):
        with pytest.raises(ToolError, match="drift_id"):
            await mcp.call_tool("revert", {"replica": "ph2", "drift_ids": bad})


async def test_list_history_returns_writes_and_setting_changes(tmp_path):
    cfg, runner, fakes = build(tmp_path, allow_writes=True)
    mcp = build_mcp(cfg, runner)
    fakes["ph1"].put(dom("x.com"))
    await call(mcp, "run_check")
    drift = (await call(mcp, "list_drift", replica="ph2"))["drift"][0]
    await call(mcp, "revert", replica="ph2", drift_ids=[drift["drift_id"]])
    runner.history.record_change(
        SettingChange(None, datetime.now(UTC), "admin", "ph2", "auto_revert_on")
    )

    entries = (await call(mcp, "list_history"))["entries"]
    assert [e["kind"] for e in entries] == ["setting_change", "write"]
    change, write = entries
    assert change["instance"] == "ph2" and change["before"] is None
    assert change["change"] == "auto_revert_on" and change["actor"] == "admin"
    assert write["action"] == "revert" and write["actor"] == "agent"

    only_changes = (await call(mcp, "list_history", action="settings"))["entries"]
    assert [e["kind"] for e in only_changes] == ["setting_change"]
    only_writes = (await call(mcp, "list_history", action="revert"))["entries"]
    assert [e["kind"] for e in only_writes] == ["write"]


async def test_setting_change_without_instance_has_null_instance(tmp_path):
    cfg, runner, _ = build(tmp_path)
    runner.history.record_change(
        SettingChange(None, datetime.now(UTC), "admin", "", "auto_revert_off")
    )
    entries = (await call(build_mcp(cfg, runner), "list_history"))["entries"]
    assert entries[0]["kind"] == "setting_change" and entries[0]["instance"] is None


# -- over HTTP -----------------------------------------------------------------------

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def rpc(method, params=None, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


INIT = rpc(
    "initialize",
    {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
)


def test_http_requires_token(tmp_path):
    cfg, runner, _ = build(tmp_path)
    with TestClient(create_app(cfg, runner=runner, start_scheduler=False)) as client:
        assert client.post("/mcp", json=INIT, headers=HEADERS).status_code == 401
        wrong = {**HEADERS, "Authorization": "Bearer nope"}
        assert client.post("/mcp", json=INIT, headers=wrong).status_code == 401


def test_http_initialize_list_and_call(tmp_path):
    cfg, runner, fakes = build(tmp_path)
    fakes["ph1"].put(dom("x.com"))
    asyncio.run(runner.check())
    auth = {**HEADERS, "Authorization": f"Bearer {TOKEN}"}
    with TestClient(create_app(cfg, runner=runner, start_scheduler=False)) as client:
        r = client.post("/mcp", json=INIT, headers=auth)
        assert r.status_code == 200, r.text
        assert r.json()["result"]["serverInfo"]["name"] == "plumb"
        tools = client.post("/mcp", json=rpc("tools/list", id_=2), headers=auth).json()
        assert "list_drift" in {t["name"] for t in tools["result"]["tools"]}
        r = client.post(
            "/mcp",
            json=rpc("tools/call", {"name": "list_drift", "arguments": {"replica": "ph2"}}, 3),
            headers=auth,
        )
        payload = r.json()["result"]
        drift = payload.get("structuredContent") or json.loads(payload["content"][0]["text"])
        assert drift["drift"][0]["kind"] == "missing"


def test_no_token_means_no_endpoint(tmp_path):
    cfg, runner, _ = build(tmp_path, token=None)
    with TestClient(create_app(cfg, runner=runner, start_scheduler=False)) as client:
        assert client.post("/mcp", json=INIT, headers=HEADERS).status_code in (404, 405)


@pytest.mark.parametrize("token", ["short"])
def test_short_token_rejected(tmp_path, token):
    from plumb.config import ConfigError, load_config

    (tmp_path / "c.yml").write_text(
        "auth: none\nprimary: {name: a, url: 'https://a', password_env: P}\n"
        "replicas: [{name: b, url: 'https://b', password_env: P}]\n"
    )
    with pytest.raises(ConfigError, match="PLUMB_MCP_TOKEN"):
        load_config(
            tmp_path / "c.yml", env={"P": "x", "PLUMB_SECRET_KEY": "k", "PLUMB_MCP_TOKEN": token}
        )


async def test_mass_delete_revert_refused_for_agent(tmp_path):
    cfg, runner, fakes = build(tmp_path, allow_writes=True)
    mcp = build_mcp(cfg, runner)
    fakes["ph2"].put(*[bl(f"x{i}") for i in range(5)])
    await call(mcp, "run_check")
    ids = [d["drift_id"] for d in (await call(mcp, "list_drift", replica="ph2"))["drift"]]
    with pytest.raises(ToolError, match="more than half"):
        await mcp.call_tool("revert", {"replica": "ph2", "drift_ids": ids})
    assert len(fakes["ph2"].state[Setting.BLOCKLISTS]) == 5
    out = await call(mcp, "revert", replica="ph2", drift_ids=ids[:4])  # a small Revert
    assert all(r["ok"] for r in out["results"])
    assert len(fakes["ph2"].state[Setting.BLOCKLISTS]) == 1


READ = "r" * 32


def tools_over_http(client, token):
    auth = {**HEADERS, "Authorization": f"Bearer {token}"}
    client.post("/mcp", json=INIT, headers=auth)
    r = client.post("/mcp", json=rpc("tools/list", id_=2), headers=auth)
    assert r.status_code == 200, r.text
    return {t["name"] for t in r.json()["result"]["tools"]}


def test_read_token_reaches_read_tools_only(tmp_path):
    cfg, runner, _ = build(tmp_path, allow_writes=True)
    cfg.mcp_read_token = SecretStr(READ)
    with TestClient(create_app(cfg, runner=runner, start_scheduler=False)) as client:
        assert "revert" in tools_over_http(client, TOKEN)  # the write token is unchanged
        read = tools_over_http(client, READ)
        assert "list_drift" in read and not read & {"revert", "promote", "undo"}


def test_read_token_alone_turns_mcp_on(tmp_path):
    cfg, runner, _ = build(tmp_path, allow_writes=True, token=None)
    cfg.mcp_read_token = SecretStr(READ)
    with TestClient(create_app(cfg, runner=runner, start_scheduler=False)) as client:
        assert "revert" not in tools_over_http(client, READ)
        assert client.post("/mcp", json=INIT, headers=HEADERS).status_code == 401


@pytest.mark.parametrize(
    "read,match",
    [("short", "at least 24"), (TOKEN, "must differ")],
)
def test_bad_read_token_rejected(tmp_path, read, match):
    from plumb.config import ConfigError, load_config

    env = {"PLUMB_SECRET_KEY": "k", "PLUMB_MCP_TOKEN": TOKEN, "PLUMB_MCP_READ_TOKEN": read}
    (tmp_path / "c.yml").write_text("auth: none\n")
    with pytest.raises(ConfigError, match=f"PLUMB_MCP_READ_TOKEN: .*{match}"):
        load_config(tmp_path / "c.yml", env=env)
