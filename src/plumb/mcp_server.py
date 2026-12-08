"""MCP server so an agent can run Checks, read Drift and History, and (opt-in) resolve Drift.

Served at /mcp inside the Plumb app over streamable HTTP. It shares the Runner, so agents and
the UI use the same lock, History and notifications. Every write is recorded with actor "agent".
"""

from __future__ import annotations

import hmac
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from .apply import ItemResult, MassDelete
from .config import AppConfig
from .diff import DRIFT_KIND_LABELS, Drift, drift_id, parse_drift_id
from .history import HistoryEntry, SettingChange
from .items import SETTING_LABELS, Item, identity
from .pihole import InstanceUnreachable, PiholeError
from .runner import Runner

ACTOR = "agent"

INSTRUCTIONS = """\
Plumb keeps several Pi-hole Instances showing the same blocking behaviour.
One Instance is the Primary (the source of truth); the others are Replicas.
A Check compares every Replica with the Primary. Each difference is Drift:
  - missing: on the Primary, not on the Replica
  - extra: on the Replica, not on the Primary
  - changed: on both, with different fields
A Conflict is Drift on the same Item that differs between two or more Replicas.
To resolve Drift: Revert makes the Replica match the Primary; Promote writes the
Replica's version to the Primary. A Conflict can only be Reverted.
Every Revert, Promote and Undo is kept in History and can be undone.

How to work:
  1. Call get_status, or run_check for fresh results.
  2. Call list_drift for a Replica and read each entry before acting.
  3. Prefer Revert: the Primary is where people make their edits. Only Promote when
     the user asked to keep a Replica's change.
  4. Pass the drift_id values from list_drift to revert or promote.
  5. Report each Item's result to the user. If one says "changed since you looked",
     run a Check and review again rather than retrying blindly.
"""


def _item(item: Item | None) -> dict[str, Any] | None:
    return None if item is None else dict(item.fields)


def _drift(d: Drift) -> dict[str, Any]:
    return {
        "drift_id": drift_id(d.setting, d.key),
        "shared_setting": SETTING_LABELS[d.setting],
        "item": identity(d.setting, d.key),
        "kind": d.kind.value,
        "kind_label": DRIFT_KIND_LABELS[d.kind],
        "primary": _item(d.primary_state),
        "replica": _item(d.replica_state),
        "conflict": d.conflict,
        "can_promote": not d.conflict,
    }


def _result(r: ItemResult) -> dict[str, Any]:
    return {
        "drift_id": drift_id(r.setting, r.key) if r.key else None,
        "item": identity(r.setting, r.key) if r.key else None,
        "ok": r.ok,
        "message": r.message,
    }


def _write(e: HistoryEntry) -> dict[str, Any]:
    return {
        "kind": "write",
        "id": e.id,
        "at": e.at.isoformat(),
        "actor": e.actor,
        "action": e.action,
        "instance": e.instance,
        "shared_setting": SETTING_LABELS[e.setting],
        "item": identity(e.setting, e.item_key),
        "before": _item(e.before),
        "after": _item(e.after),
        "ok": e.ok,
        "error": e.error,
        "undo_of": e.undo_of,
    }


def _change(c: SettingChange) -> dict[str, Any]:
    return {
        "kind": "setting_change",
        "id": c.id,
        "at": c.at.isoformat(),
        "actor": c.actor,
        "instance": c.instance or None,
        "change": c.change,
        "before": c.before,
        "after": c.after,
    }


def build_mcp(cfg: AppConfig, runner: Runner, writes: bool = True) -> MCPServer:
    """The tools agents get. writes=False builds the read-only server for PLUMB_MCP_READ_TOKEN;
    otherwise the write tools follow mcp.allow_writes."""
    mcp = MCPServer(name="plumb", title="Plumb", instructions=INSTRUCTIONS, version=__version__)
    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)
    write_hint = ToolAnnotations(
        read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
    )

    def ready() -> None:
        if cfg.primary is None:
            raise ToolError("Plumb isn't set up yet. A person must finish Setup in the web UI.")

    def status() -> dict[str, Any]:
        latest = runner.latest
        instances = []
        for inst in cfg.instances:
            is_primary = inst.name == cfg.primary.name
            drift = latest.drift.get(inst.name, []) if latest else []
            instances.append(
                {
                    "name": inst.name,
                    "role": "Primary" if is_primary else "Replica",
                    "status": (latest.statuses.get(inst.name) if latest else None) or "not checked",
                    "drift_count": None if is_primary else len(drift),
                    "conflict_count": None if is_primary else sum(d.conflict for d in drift),
                }
            )
        return {
            "last_check_at": latest.at.isoformat() if latest else None,
            "primary_reachable": latest.primary_reachable if latest else None,
            "check_interval_seconds": cfg.check_interval_seconds,
            "writes_enabled": cfg.mcp.allow_writes,
            "instances": instances,
        }

    def need_replica(replica: str) -> None:
        ready()
        replicas = [r.name for r in cfg.replicas]  # read per call: Setup fills them in later
        if replica not in replicas:
            raise ToolError(f"There's no Replica called {replica!r}. Replicas: {replicas}")

    @mcp.tool(annotations=read_only)
    def get_status() -> dict[str, Any]:
        """Each Instance's status (ok, drift, unreachable, login_failed, stale, rebuilding) and
        Drift counts, from the last Check. Doesn't contact the Pi-holes."""
        ready()
        return status()

    @mcp.tool(annotations=read_only)
    async def run_check() -> dict[str, Any]:
        """Run a Check now: read every Instance and compare each Replica with the Primary.
        Only reads from the Pi-holes. Returns the same shape as get_status."""
        ready()
        await runner.check()
        return status()

    @mcp.tool(annotations=read_only)
    def list_drift(replica: str) -> dict[str, Any]:
        """List the Drift for one Replica from the last Check, grouped by Item. Each entry's
        drift_id is what revert and promote take. Conflicts have can_promote false."""
        need_replica(replica)
        latest = runner.latest
        entries = latest.drift.get(replica, []) if latest else []
        return {
            "replica": replica,
            "primary": cfg.primary.name,
            "status": latest.statuses.get(replica) if latest else "not checked",
            "last_check_at": latest.at.isoformat() if latest else None,
            "drift": [_drift(d) for d in entries],
        }

    @mcp.tool(annotations=read_only)
    def list_history(
        instance: str | None = None, action: str | None = None, limit: int = 20
    ) -> dict[str, Any]:
        """Recent History, newest first. Entries are writes or setting changes (field kind).
        Writes are Revert, Promote and Undo; setting changes are Auto-revert on or off and
        Settings edits. Action may be revert, promote, undo or settings. Filter by Instance
        name. Each write's id can be passed to undo."""
        if action not in (None, "revert", "promote", "undo", "settings"):
            raise ToolError("action must be revert, promote, undo or settings")
        entries, _ = runner.history.timeline(
            instance=instance, action=action, limit=max(1, min(limit, 100))
        )
        return {
            "entries": [_write(e) if isinstance(e, HistoryEntry) else _change(e) for e in entries]
        }

    async def health_of(name: str) -> list[dict[str, Any]] | dict[str, str]:
        try:
            async with runner.client_factory(cfg.instance(name)) as client:
                return await client.blocklist_health()
        except (InstanceUnreachable, PiholeError) as err:
            return {"error": str(err)}

    @mcp.tool(annotations=read_only)
    async def blocklist_health(instance: str | None = None) -> dict[str, Any]:
        """Each blocklist's download status, domain count and last update, read from the Pi-hole
        now. instance: one Instance's name, or leave it out for all Instances. Read-only."""
        ready()
        names = [i.name for i in cfg.instances]
        if instance is not None and instance not in names:
            raise ToolError(f"There's no Instance called {instance}")
        chosen = names if instance is None else [instance]
        return {"instances": {name: await health_of(name) for name in chosen}}

    if writes and cfg.mcp.allow_writes:

        async def apply(action: str, replica: str, drift_ids: list[str]) -> dict[str, Any]:
            need_replica(replica)
            if not drift_ids:
                raise ToolError("Pass at least one drift_id from list_drift")
            try:
                selection = [parse_drift_id(i) for i in drift_ids]
            except (ValueError, TypeError) as err:
                raise ToolError(f"{err}. Use drift_id values from list_drift.") from None
            try:
                results = await runner.apply(action, replica, selection, ACTOR)
            except MassDelete as err:  # no override over MCP: a person decides this in the UI
                raise ToolError(f"{err} An agent can't override this.") from None
            return {"action": action, "replica": replica, "results": [_result(r) for r in results]}

        @mcp.tool(annotations=write_hint)
        async def revert(replica: str, drift_ids: list[str]) -> dict[str, Any]:
            """Revert: make the Replica's Items match the Primary. Changes live DNS on that
            Replica. drift_ids come from list_drift. Recorded in History; can be undone.
            Refused when it would delete more than half of a Shared setting's Items on the
            Replica (at least 5): that usually means the Primary was reset."""
            return await apply("revert", replica, drift_ids)

        @mcp.tool(annotations=write_hint)
        async def promote(replica: str, drift_ids: list[str]) -> dict[str, Any]:
            """Promote: write the Replica's version of these Items to the Primary. Changes live
            DNS on the Primary, so only do this when the user wants the Replica's change kept.
            Refused for Conflicts. Recorded in History; can be undone."""
            return await apply("promote", replica, drift_ids)

        @mcp.tool(annotations=write_hint)
        async def undo(entry_id: int) -> dict[str, Any]:
            """Undo one History entry by writing back the Item's earlier state. Refused if the
            Item changed since that entry."""
            ready()
            return _result(await runner.undo(entry_id, ACTOR))

    return mcp


class BearerGuard:
    """Sends each request to the MCP server its `Authorization: Bearer <token>` unlocks:
    PLUMB_MCP_TOKEN's, or PLUMB_MCP_READ_TOKEN's read-only one. Anything else gets 401."""

    def __init__(self, apps: dict[str, ASGIApp]):
        self.apps = [(f"Bearer {token}".encode(), app) for token, app in apps.items()]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # nothing to check; any server handles it the same
            await self.apps[0][1](scope, receive, send)
            return
        sent = dict(scope["headers"]).get(b"authorization", b"")
        # compare against every token, so timing doesn't reveal which one was close
        matches = [app for token, app in self.apps if hmac.compare_digest(sent, token)]
        if not matches:
            await JSONResponse(
                {"error": "missing or wrong bearer token"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
            return
        await matches[0](scope, receive, send)


def mcp_asgi_app(servers: dict[str, MCPServer]) -> ASGIApp:
    """/mcp for each bearer token and the server it reaches."""
    apps = {}
    for token, mcp in servers.items():
        # The bearer token is the protection here: browsers never attach it on their own, so
        # DNS-rebinding checks (which need a fixed Host list) would only block LAN hostnames.
        mcp.streamable_http_app(
            stateless_http=True,
            json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        apps[token] = StreamableHTTPASGIApp(mcp.session_manager)
    return BearerGuard(apps)
