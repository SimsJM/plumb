"""Web routes and templates."""

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request, Depends, Form, Query, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .config import DriftCatcherConfig, validate_config
from .diff import CheckResult, DriftEntry, run_check
from .pihole import PiholeClient, InstanceUnreachable
from .history import (
    init_database,
    insert_history_entry,
    get_history_entries,
)
from .auth import login, logout, require_auth, require_csrf, health_check


logger = logging.getLogger(__name__)

# Templates setup
templates = Jinja2Templates(directory="web/templates")


async def get_config() -> DriftCatcherConfig:  # noqa: F811
    """Get configuration from environment."""
    import os

    config_path = os.environ.get("DRIFT_CONFIG", "/config/config.yml")
    return load_config(config_path)


def load_config(config_path: str) -> DriftCatcherConfig:  # noqa: F821
    """Load configuration file."""
    from .config import load_config as _load_config

    return _load_config(config_path)


# =============================================================================
# Routes
# =============================================================================

@app.get("/healthz")
async def health(request: Request):
    """Health check endpoint for Docker."""
    return {"status": "ok"}


@app.get("/")
async def dashboard(
    request: Request,
    config=Depends(get_config),  # noqa: F811
):
    """Dashboard showing all instances."""
    if not request.session.get("is_authenticated"):
        return RedirectResponse("/login", status_code=302)

    result = await run_check(
        primary=PiholeClient(config.primary.name, config.primary.url, config.primary.password_env),  # type: ignore
        replicas=[
            PiholeClient(r.name, r.url, r.password_env) for r in config.replicas  # type: ignore
        ],
    )

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "result": result,
            "config": config,
        },
    )


@app.get("/replicas/{name}")
async def replica_drift_view(
    request: Request,
    name: str,
    config=Depends(get_config),  # noqa: F811
):
    """View drift for a specific replica."""
    if not request.session.get("is_authenticated"):
        return RedirectResponse("/login", status_code=302)

    result = await run_check(
        primary=PiholeClient(config.primary.name, config.primary.url, config.primary.password_env),  # type: ignore
        replicas=[
            PiholeClient(r.name, r.url, r.password_env) for r in config.replicas  # type: ignore
        ],
    )

    replica_drifts = result.replicas.get(name, ([False], []))
    reachable, drifts = replica_drifts

    return templates.TemplateResponse(
        "replica_drift.html",
        {
            "request": request,
            "result": result,
            "name": name,
            "reachable": reachable,
            "drifts": drifts,
            "config": config,
        },
    )


@app.get("/history")
async def history_view(
    request: Request,
    limit: int = Query(default=50),
    instance_filter: str | None = None,
    action_filter: str | None = None,
    setting_filter: str | None = None,
    config=Depends(get_config),  # noqa: F811
):
    """View history with optional filters."""
    if not request.session.get("is_authenticated"):
        return RedirectResponse("/login", status_code=302)

    entries = get_history_entries(
        limit=limit,
        instance_filter=instance_filter,
        action_filter=action_filter,
        setting_filter=setting_filter,
    )

    return templates.TemplateResponse(
        "history.html",
        {
            "request": request,
            "entries": entries,
            "filters": {"instance": instance_filter, "action": action_filter, "setting": setting_filter},
            "config": config,
        },
    )


@app.post("/api/revert")
async def revert_selected(
    request: Request,
    replica_name: str = Form(...),
    drift_keys: list[str] = Form(...),
    config=Depends(get_config),  # noqa: F811
):
    """Revert selected drift entries."""
    if not require_auth(request):
        return RedirectResponse("/login", status_code=302)

    if not require_csrf(request):
        return Response("CSRF failed", status_code=403)

    result = await run_check(
        primary=PiholeClient(config.primary.name, config.primary.url, config.primary.password_env),  # type: ignore
        replicas=[
            PiholeClient(r.name, r.url, r.password_env) for r in config.replicas  # type: ignore
        ],
    )

    replica_drifts = result.replicas.get(replica_name, ([False], []))
    reachable, drifts = replica_drifts

    if not reachable:
        return JSONResponse({"error": f"Instance {replica_name} is unreachable"}, status_code=409)

    # Parse drift keys and find matching entries
    operations = []
    for key_str in drift_keys:
        try:
            setting, item_key_json = key_str.split(":", 1)
            import json
            item_key = tuple(json.loads(item_key_json))
            operations.append((setting, item_key, None))  # None means revert (use primary_state)
        except Exception as e:
            logger.error(f"Failed to parse drift key {key_str}: {e}")

    # Apply reverts
    instance = PiholeClient(replica_name, config.primary.url, config.primary.password_env)  # type: ignore
    results = await apply_revert(instance, operations)

    return JSONResponse({"results": [r.dict() for r in results]})


@app.post("/api/promote")
async def promote_selected(
    request: Request,
    replica_name: str = Form(...),
    drift_keys: list[str] = Form(...),
    config=Depends(get_config),  # noqa: F811
):
    """Promote selected drift entries to Primary."""
    if not require_auth(request):
        return RedirectResponse("/login", status_code=302)

    if not require_csrf(request):
        return Response("CSRF failed", status_code=403)

    result = await run_check(
        primary=PiholeClient(config.primary.name, config.primary.url, config.primary.password_env),  # type: ignore
        replicas=[
            PiholeClient(r.name, r.url, r.password_env) for r in config.replicas  # type: ignore
        ],
    )

    replica_drifts = result.replicas.get(replica_name, ([False], []))
    reachable, drifts = replica_drifts

    if not reachable:
        return JSONResponse({"error": f"Instance {replica_name} is unreachable"}, status_code=409)

    # Parse drift keys and find matching entries
    operations = []
    for key_str in drift_keys:
        try:
            setting, item_key_json = key_str.split(":", 1)
            import json
            item_key = tuple(json.loads(item_key_json))
            operations.append((setting, item_key, None))  # None means promote (use replica_state)
        except Exception as e:
            logger.error(f"Failed to parse drift key {key_str}: {e}")

    # Apply promotes
    instance = PiholeClient(replica_name, config.primary.url, config.primary.password_env)  # type: ignore
    results = await apply_promote(instance, operations)

    return JSONResponse({"results": [r.dict() for r in results]})


@app.post("/api/undo")
async def undo_history_entry(
    request: Request,
    history_id: int = Form(...),
    config=Depends(get_config),  # noqa: F811
):
    """Undo a history entry."""
    if not require_auth(request):
        return RedirectResponse("/login", status_code=302)

    if not require_csrf(request):
        return Response("CSRF failed", status_code=403)

    entries = get_history_entries(limit=1, offset=history_id - 1)
    if not entries:
        return JSONResponse({"error": "History entry not found"}, status_code=404)

    history_entry = entries[0]
    instance_name = history_entry["instance"]

    # Find the correct PiholeClient for this instance
    config=Depends(get_config)  # noqa: F811
    if instance_name == config.primary.name:  # type: ignore
        instance = PiholeClient(config.primary.name, config.primary.url, config.primary.password_env)  # type: ignore
    else:
        for r in config.replicas:  # type: ignore
            if r.name == instance_name:
                instance = PiholeClient(r.name, r.url, r.password_env)
                break

    before = history_entry.get("before")
    setting = history_entry["setting"]
    item_key = history_entry["item_key"]

    result = await undo_history_entry(instance, before, setting, item_key)

    if result.ok:
        # Insert new history entry for the undo
        insert_history_entry(
            actor=request.session.get("actor", "admin"),
            action="undo",
            instance=instance_name,
            setting=setting,
            item_key=item_key,
            before=None,  # We're writing 'before' from the original entry
            after=history_entry.get("after"),
            undo_of=history_id,
            ok=True,
        )

    return JSONResponse({"ok": result.ok, "error": result.error})


@app.post("/api/check")
async def trigger_check(
    request: Request,
    config=Depends(get_config),  # noqa: F811
):
    """Trigger an immediate check."""
    if not require_auth(request):
        return RedirectResponse("/login", status_code=302)

    result = await run_check(
        primary=PiholeClient(config.primary.name, config.primary.url, config.primary.password_env),  # type: ignore
        replicas=[
            PiholeClient(r.name, r.url, r.password_env) for r in config.replicas  # type: ignore
        ],
    )

    return JSONResponse({"result": result.dict()})


# =============================================================================
# Helper functions (need to be moved to apply.py)
# =============================================================================

async def apply_revert(instance: PiholeClient, operations: list[tuple[str, tuple[Any, ...], dict]]) -> list[dict]:  # noqa: F821
    """Apply revert operations."""
    results = []
    for setting, key, fields in operations:
        result = await apply_single_operation(instance, setting, key, None)  # None means use primary_state
        results.append(result.dict())
    return results


async def apply_promote(instance: PiholeClient, operations: list[tuple[str, tuple[Any, ...], dict]]) -> list[dict]:  # noqa: F821
    """Apply promote operations."""
    results = []
    for setting, key, fields in operations:
        result = await apply_single_operation(instance, setting, key, None)  # None means use replica_state
        results.append(result.dict())
    return results


async def undo_history_entry(
    instance: PiholeClient,
    before: dict[str, Any] | None,
    setting: str,
    item_key: tuple[Any, ...],
) -> dict:  # noqa: F821
    """Undo a history entry."""
    result = await apply_single_operation(instance, setting, item_key, before)
    return result.dict()


# =============================================================================
# FastAPI app factory
# =============================================================================

def create_app(config: DriftCatcherConfig | None = None):  # noqa: F811
    """Create the FastAPI application."""
    from fastapi import FastAPI

    app = FastAPI(title="Drift Catcher", version="0.1.0")

    # Add session middleware
    app.add_middleware(SessionMiddleware, secret_key=config.DRIFT_SECRET_KEY if config else "dev-secret-key")  # type: ignore

    # Include routes
    from . import web_routes as wr

    app.include_router(wr.router)

    return app