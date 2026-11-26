"""Server-rendered pages: Dashboard, Drift view, History, login."""

from __future__ import annotations

import json
import math
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from ..auth import check_password, csrf_token, current_actor, verify_csrf
from ..diff import DRIFT_KIND_LABELS, Drift
from ..items import SETTING_LABELS, Item, Setting

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

STATUS_WORDS = {
    "ok": "In step",
    "drift": "Drift",
    "unreachable": "Unreachable",
    "stale": "Stale",
    "rebuilding": "Rebuilding",
    None: "Not checked",
}
STATUS_CLASS = {"ok": "in-step", "drift": "drift"}
PAGE_SIZE = 50


def identity(setting: Setting, key: tuple) -> str:
    match setting:
        case Setting.BLOCKLISTS:
            return f"{key[0]} · {key[1]}"
        case Setting.DOMAINS:
            return f"{key[0]} · {key[1]} {key[2]}"
        case Setting.LOCAL_DNS:
            return f"{key[1]} → {key[0]}"
        case _:
            return key[0] if key else ""


def describe(item: Item | None) -> list[tuple[str, str]]:
    """An Item's fields as (name, readable value) pairs, for table cells."""
    if item is None:
        return []
    out = []
    order = ("enabled", "groups", "comment", "target", "ttl")
    fields = sorted(item.fields.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 9)
    for name, value in fields:
        if name == "enabled":
            out.append((name, "enabled" if value else "disabled"))
        elif name == "groups":
            out.append((name, "groups: " + (", ".join(value) or "none")))
        elif name == "comment":
            if value:
                out.append((name, f"comment: {value}"))
        elif name == "ttl":
            if value is not None:
                out.append((name, f"ttl {value}"))
        else:
            out.append((name, str(value)))
    return out or [("", "present")]


def changed_fields(d: Drift) -> set[str]:
    if d.primary_state is None or d.replica_state is None:
        return set()
    p, r = d.primary_state.fields, d.replica_state.fields
    return {k for k in p.keys() | r.keys() if p.get(k) != r.get(k)}


def selection_value(d: Drift) -> str:
    return f"{d.setting.value}|{json.dumps(list(d.key))}"


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    cfg = request.app.state.cfg
    return templates.TemplateResponse(
        request,
        name,
        {
            "csrf_token": csrf_token(request),
            "cfg": cfg,
            "auth": cfg.auth,
            "STATUS_WORDS": STATUS_WORDS,
            "STATUS_CLASS": STATUS_CLASS,
            "SETTING_LABELS": SETTING_LABELS,
            "KIND_LABELS": DRIFT_KIND_LABELS,
            "identity": identity,
            "describe": describe,
            "changed_fields": changed_fields,
            "selection_value": selection_value,
            **ctx,
        },
        status_code=status_code,
    )


def _dashboard_ctx(request: Request) -> dict:
    cfg = request.app.state.cfg
    latest = request.app.state.runner.latest
    statuses = latest.statuses if latest else {}
    drift = latest.drift if latest else {}
    conflicts = {(d.setting, d.key) for ds in drift.values() for d in ds if d.conflict}
    return {
        "latest": latest,
        "statuses": statuses,
        "drift": drift,
        "in_step": sum(1 for r in cfg.replicas if statuses.get(r.name) in ("ok",)),
        "drift_total": sum(len(ds) for ds in drift.values()),
        "conflict_total": len(conflicts),
    }


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, actor: str = Depends(current_actor)):
    return render(request, "dashboard.html", **_dashboard_ctx(request))


@router.post("/check", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def check_now(request: Request, actor: str = Depends(current_actor)):
    await request.app.state.runner.check()
    if request.headers.get("HX-Request") and request.headers.get("HX-Target") == "instances":
        return render(request, "_instances.html", **_dashboard_ctx(request))
    return RedirectResponse(request.headers.get("referer") or "/", status_code=303)


def _replica_or_404(request: Request, name: str) -> None:
    if name not in {r.name for r in request.app.state.cfg.replicas}:
        raise HTTPException(404, f"There's no Replica called {name}")


def _drift_ctx(request: Request, name: str) -> dict:
    latest = request.app.state.runner.latest
    entries = latest.drift.get(name, []) if latest else []
    grouped = {s: [d for d in entries if d.setting is s] for s in Setting}
    return {
        "replica": name,
        "latest": latest,
        "status": latest.statuses.get(name) if latest else None,
        "grouped": {s: ds for s, ds in grouped.items() if ds},
        "has_drift": bool(entries),
    }


@router.get("/replicas/{name}", response_class=HTMLResponse)
async def drift_view(request: Request, name: str, actor: str = Depends(current_actor)):
    _replica_or_404(request, name)
    return render(request, "drift.html", **_drift_ctx(request, name))


@router.post(
    "/replicas/{name}/{action}", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)]
)
async def apply_drift(
    request: Request, name: str, action: str, actor: str = Depends(current_actor)
):
    _replica_or_404(request, name)
    form = await request.form()
    if action == "apply":  # one form, the clicked button says which action
        action = str(form.get("action", ""))
    if action not in ("revert", "promote"):
        raise HTTPException(404)
    selection = []
    for value in form.getlist("item"):
        try:
            setting, key = str(value).split("|", 1)
            selection.append((Setting(setting), tuple(json.loads(key))))
        except (ValueError, TypeError):
            raise HTTPException(400, "That selection isn't valid. Reload the page.") from None
    if not selection:
        return render(
            request,
            "drift.html",
            status_code=400,
            error="Nothing selected.",
            **_drift_ctx(request, name),
        )
    results = await request.app.state.runner.apply(action, name, selection, actor)
    return render(
        request, "drift.html", results=results, action=action, **_drift_ctx(request, name)
    )


@router.get("/history", response_class=HTMLResponse)
async def history_page(
    request: Request,
    instance: str = "",
    action: str = "",
    setting: str = "",
    page: int = 1,
    actor: str = Depends(current_actor),
):
    store = request.app.state.history
    setting_value = Setting(setting) if setting in {s.value for s in Setting} else None
    filters = {"instance": instance or None, "action": action or None, "setting": setting_value}
    total = store.count(**filters)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(max(1, page), pages)
    entries = store.list(**filters, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
    return render(
        request,
        "history.html",
        entries=entries,
        page=page,
        pages=pages,
        total=total,
        f_instance=instance,
        f_action=action,
        f_setting=setting_value.value if setting_value else "",
    )


@router.post(
    "/history/{entry_id}/undo", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)]
)
async def undo(request: Request, entry_id: int, actor: str = Depends(current_actor)):
    result = await request.app.state.runner.undo(entry_id, actor)
    entries = request.app.state.history.list(limit=PAGE_SIZE)
    total = request.app.state.history.count()
    return render(
        request,
        "history.html",
        entries=entries,
        page=1,
        pages=max(1, math.ceil(total / PAGE_SIZE)),
        total=total,
        f_instance="",
        f_action="",
        f_setting="",
        undo_result=result,
    )


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if request.app.state.cfg.auth == "none" or request.session.get("user"):
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html")


@router.post("/login", response_class=HTMLResponse)
async def login(request: Request, password: str = Form("")):
    if request.app.state.cfg.auth == "none":
        return RedirectResponse("/", status_code=303)
    if await check_password(request, password):
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", status_code=401, error="Wrong password.")


@router.post("/logout", dependencies=[Depends(verify_csrf)])
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
