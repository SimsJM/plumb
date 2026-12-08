"""Server-rendered pages: Dashboard, Drift view, History, login, Setup, Managing Instances."""

from __future__ import annotations

import asyncio
import hashlib
import math
import secrets
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from .. import settings
from ..apply import MASS_DELETE_MIN, MassDelete, mass_delete
from ..auth import check_password, csrf_token, current_actor, verify_csrf
from ..config import InstanceConfig, clean_url
from ..diff import DOWN, DRIFT_KIND_LABELS, Drift, DriftKind, drift_id, parse_drift_id
from ..history import HistoryEntry, SettingChange
from ..items import SETTING_LABELS, Item, Setting, identity
from ..setup import ConnectionResult, try_all, try_connection

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
# Changes when a deploy changes the CSS or JS: busts browser caches, tells open tabs to reload.
BUILD = hashlib.sha256(
    b"".join(
        f.read_bytes() for f in sorted((Path(__file__).parent / "static").rglob("*")) if f.is_file()
    )
).hexdigest()[:12]
templates.env.globals["build"] = BUILD
# Each CNAME write restarts that Pi-hole's DNS (FTL) for about 1.5 s, measured 2026-11-28.
templates.env.globals["CNAME_NOTE"] = (
    "CNAME writes restart {}'s DNS for about 2 seconds each time. "
    "Clients retry, so most won't notice."
)

STATUS_WORDS = {
    "ok": "In step",
    "drift": "Drift",
    "unreachable": "Unreachable",
    "login_failed": "Login failed",
    "stale": "Stale",
    "rebuilding": "Rebuilding",
    None: "Not checked",
}
# Login failed shares Unreachable's colour: both mean "no answer this Check", and the word differs
STATUS_CLASS = {
    "ok": "in-step",
    "drift": "drift",
    "unreachable": "unreachable",
    "login_failed": "unreachable",
}
STATUS_HELP = {
    "stale": "Results are from the last good Check, because the Primary didn't answer.",
    "rebuilding": "Rebuilding its blocklists after a change.",
}
PAGE_SIZE = 50
FIELD_ORDER = ("enabled", "groups", "comment", "target", "ttl")


def describe(item: Item | None) -> list[tuple[str, str]]:
    """An Item's fields as (name, readable value) pairs, for table cells."""
    if item is None:
        return []
    out = []
    order = FIELD_ORDER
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


def _field(item: Item | None, name: str) -> str:
    value = item.fields.get(name) if item else None
    if name == "enabled":
        return "enabled" if value else "disabled"
    if name == "groups":
        return ", ".join(value or []) or "none"
    return "empty" if value in (None, "") else str(value)


def _write(now: Item | None, then: Item | None, item: str, target: str) -> dict[str, str]:
    """One write in words: what turns `now` into `then` on `target`."""
    if now is None:
        return {"verb": "Add", "item": item, "rest": f"to {target}"}
    if then is None:
        return {"verb": "Delete", "item": item, "rest": f"from {target}"}
    rank = {f: i for i, f in enumerate(FIELD_ORDER)}
    names = {
        f for f in now.fields.keys() | then.fields.keys() if now.fields.get(f) != then.fields.get(f)
    }
    changes = "; ".join(
        f"{f}: {_field(now, f)} → {_field(then, f)}"
        for f in sorted(names, key=lambda f: rank.get(f, len(rank)))
    )
    return {"verb": "Change", "item": item, "rest": f"on {target}: {changes}"}


def write_plan(d: Drift, action: str, primary: str) -> dict[str, str]:
    """The write that Revert or Promote will make for one Drift, shown in the review step."""
    item = identity(d.setting, d.key)
    if action == "revert":
        return _write(d.replica_state, d.primary_state, item, d.replica)
    return _write(d.primary_state, d.replica_state, item, primary)


def entry_plan(e: HistoryEntry, undo: bool = False) -> dict[str, str]:
    """A History entry's write (past tense in results), or the write its Undo would make."""
    now, then = (e.after, e.before) if undo else (e.before, e.after)
    plan = _write(now, then, identity(e.setting, e.item_key), e.instance)
    if not undo:
        plan["verb"] = {"Add": "Added", "Delete": "Deleted", "Change": "Changed"}[plan["verb"]]
    return plan


def revert_plans(ds: list[Drift], primary: str) -> list[dict[str, str]]:
    """One Item's Revert writes, one per Replica that has it as Drift."""
    return [{"replica": d.replica, **write_plan(d, "revert", primary)} for d in ds]


def extra_on(ds: list[Drift]) -> list[str]:
    """Replicas where this Item is Extra (a Revert deletes it), leaving out the Default group."""
    if ds[0].setting is Setting.GROUPS and ds[0].key == ("Default",):
        return []
    return [d.replica for d in ds if d.kind is DriftKind.EXTRA]


def selection_value(d: Drift) -> str:
    return drift_id(d.setting, d.key)


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    cfg = request.app.state.cfg
    return templates.TemplateResponse(
        request,
        name,
        {
            "csrf_token": csrf_token(request),
            "cfg": cfg,
            "auth": cfg.auth,
            "update": request.app.state.update,
            "rail_statuses": latest.statuses if (latest := request.app.state.runner.latest) else {},
            "STATUS_WORDS": STATUS_WORDS,
            "STATUS_CLASS": STATUS_CLASS,
            "STATUS_HELP": STATUS_HELP,
            "DOWN": DOWN,
            "SETTING_LABELS": SETTING_LABELS,
            "KIND_LABELS": DRIFT_KIND_LABELS,
            "identity": identity,
            "describe": describe,
            "changed_fields": changed_fields,
            "selection_value": selection_value,
            "write_plan": write_plan,
            "revert_plans": revert_plans,
            "extra_on": extra_on,
            "entry_plan": entry_plan,
            **ctx,
        },
        status_code=status_code,
    )


def error_page(request: Request, status: int, heading: str, message: str) -> HTMLResponse:
    return render(request, "error.html", status_code=status, heading=heading, message=message)


def _set_flash(request: Request, path: str, **payload) -> None:
    """Keep an action's results for the page it redirects to (post, redirect, get)."""
    # shortcut: in memory, so a restart between the POST and the GET drops the results; the
    # page then says so (flash_lost). Skipped failures never reach History, so it can't rebuild.
    flashes = getattr(request.app.state, "flashes", None)
    if flashes is None:
        flashes = request.app.state.flashes = {}
    token = secrets.token_urlsafe(12)
    flashes[token] = {"path": path, **payload}
    while len(flashes) > 100:
        flashes.pop(next(iter(flashes)))
    request.session["flash"] = {"token": token, "path": path}


def _pop_flash(request: Request) -> dict:
    flashes = getattr(request.app.state, "flashes", {})
    flash = request.session.get("flash")
    if not isinstance(flash, dict) or flash.get("path") != request.url.path:
        return {}
    request.session.pop("flash")
    if flash.get("token") not in flashes:  # Plumb restarted (or dropped it) after the action
        return {"flash_lost": True}
    payload = dict(flashes.pop(flash["token"]))
    payload.pop("path")
    return payload


def _dashboard_ctx(request: Request) -> dict:
    cfg = request.app.state.cfg
    latest = request.app.state.runner.latest
    statuses = latest.statuses if latest else {}
    drift = latest.drift if latest else {}
    conflicts = {(d.setting, d.key) for ds in drift.values() for d in ds if d.conflict}
    names = [r.name for r in cfg.replicas]
    unreachable = [n for n in names if statuses.get(n) in DOWN]
    history = request.app.state.history
    answered = {
        n: s.last_check_at
        for n in [cfg.primary.name, *names]
        if statuses.get(n) in DOWN and (s := history.get_state(n))
    }
    return {
        "manage": not request.app.state.instances_from_yaml,
        "yaml_ignored": request.app.state.yaml_ignored,
        "config_writes": request.app.state.runner.config_writes,
        "latest": latest,
        "statuses": statuses,
        "drift": drift,
        "in_step": sum(1 for n in names if statuses.get(n) == "ok"),
        "unreachable": unreachable,
        "answered": answered,
        "drift_total": sum(len(ds) for ds in drift.values()),
        "shared_total": sum(
            n >= 2
            for n in Counter((d.setting, d.key) for ds in drift.values() for d in ds).values()
        ),
        "conflict_total": len(conflicts),
        # where the Drift and Conflicts tiles link: the first Replica that has some
        "drift_link": next((n for n in names if drift.get(n)), None),
        "conflict_link": next(
            (n for n in names if any(d.conflict for d in drift.get(n, []))), None
        ),
    }


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, actor: str = Depends(current_actor)):
    return render(request, "dashboard.html", **_dashboard_ctx(request), **_pop_flash(request))


@router.post("/check", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def check_now(request: Request, actor: str = Depends(current_actor)):
    await request.app.state.runner.check()
    if request.headers.get("HX-Request") and request.headers.get("HX-Target") == "instances":
        return render(request, "_instances.html", oob_rail=True, **_dashboard_ctx(request))
    return RedirectResponse(request.headers.get("referer") or "/", status_code=303)


def _replica_or_404(request: Request, name: str) -> None:
    if name not in {r.name for r in request.app.state.cfg.replicas}:
        raise HTTPException(404, f"There's no Replica called {name}")


def _drift_ctx(request: Request, name: str) -> dict:
    latest = request.app.state.runner.latest
    entries = latest.drift.get(name, []) if latest else []
    grouped = {s: [d for d in entries if d.setting is s] for s in Setting}
    counts = request.app.state.runner.item_counts.get(name, {})
    return {
        "mass_delete": mass_delete(counts, entries),  # met with every Extra Item selected
        "item_counts": {s.value: n for s, n in counts.items()},
        "mass_delete_min": MASS_DELETE_MIN,
        "manage": not request.app.state.instances_from_yaml,
        "replica": name,
        "latest": latest,
        "status": latest.statuses.get(name) if latest else None,
        "grouped": {s: ds for s, ds in grouped.items() if ds},
        "has_drift": bool(entries),
    }


@router.get("/replicas/{name}", response_class=HTMLResponse)
async def drift_view(request: Request, name: str, actor: str = Depends(current_actor)):
    _replica_or_404(request, name)
    flash = _pop_flash(request)
    store = request.app.state.history
    entries = [store.get(r.entry_id) for r in flash.get("results", []) if r.entry_id]
    return render(
        request,
        "drift.html",
        **_drift_ctx(request, name),
        **flash,
        result_entries={e.id: e for e in entries if e},
    )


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
            selection.append(parse_drift_id(str(value)))
        except (ValueError, TypeError):
            raise HTTPException(400, "That selection isn't valid. Reload the page.") from None
    if not selection:
        return render(
            request,
            "drift.html",
            status_code=400,
            error="Nothing selected. Tick the Items to change, then choose Revert or Promote.",
            **_drift_ctx(request, name),
        )
    try:
        results = await request.app.state.runner.apply(
            action, name, selection, actor, form.get("confirm_mass_delete") == "1"
        )
    except MassDelete as err:
        return render(
            request, "drift.html", status_code=400, error=str(err), **_drift_ctx(request, name)
        )
    path = f"/replicas/{name}"
    _set_flash(request, path, results=results, action=action)
    return RedirectResponse(path, status_code=303)


def _all_ctx(request: Request) -> dict:
    """Items with Drift on two or more Replicas, each listed once, with the Replicas it affects."""
    cfg = request.app.state.cfg
    runner = request.app.state.runner
    latest = runner.latest
    drift = latest.drift if latest else {}
    by_item: dict[tuple, list[Drift]] = {}
    for rep in cfg.replicas:  # config order, so every list of Replicas reads the same way
        for d in drift.get(rep.name, []):
            by_item.setdefault((d.setting, d.key), []).append(d)
    shared = {k: ds for k, ds in by_item.items() if len(ds) >= 2}
    grouped = {s: {k: ds for k, ds in shared.items() if k[0] is s} for s in Setting}
    names = [r.name for r in cfg.replicas]
    return {
        "latest": latest,
        "grouped": {s: g for s, g in grouped.items() if g},
        "replicas": names,
        "item_counts": {
            n: {s.value: c for s, c in runner.item_counts.get(n, {}).items()} for n in names
        },
        "mass_delete": {
            n: hit
            for n in names
            if (
                hit := mass_delete(
                    runner.item_counts.get(n, {}),
                    [d for ds in shared.values() for d in ds if d.replica == n],
                )
            )
        },
        "mass_delete_min": MASS_DELETE_MIN,
    }


@router.get("/revert-all", response_class=HTMLResponse)
async def revert_all_view(request: Request, actor: str = Depends(current_actor)):
    flash = _pop_flash(request)
    store = request.app.state.history
    ids = [r.entry_id for rs in flash.get("results", {}).values() for r in rs if r.entry_id]
    entries = [store.get(i) for i in ids]
    return render(
        request,
        "revert_all.html",
        **_all_ctx(request),
        **flash,
        result_entries={e.id: e for e in entries if e},
    )


@router.post("/revert-all", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def revert_all(request: Request, actor: str = Depends(current_actor)):
    form = await request.form()
    selection = []
    for value in form.getlist("item"):
        try:
            selection.append(parse_drift_id(str(value)))
        except (ValueError, TypeError):
            raise HTTPException(400, "That selection isn't valid. Reload the page.") from None
    if not selection:
        return render(
            request,
            "revert_all.html",
            status_code=400,
            error="Nothing selected. Tick the Items to Revert.",
            **_all_ctx(request),
        )
    results = await request.app.state.runner.apply_all(
        selection, actor, form.get("confirm_mass_delete") == "1"
    )
    _set_flash(request, "/revert-all", results=results)
    return RedirectResponse("/revert-all", status_code=303)


ACTOR_FILTERS = {"you": "You", "agent": "Agent (MCP)", "auto": "Auto-revert"}


def _date_or_blank(value: str) -> str:
    """A YYYY-MM-DD filter date, or "" when it isn't one (ignored, never an error)."""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


@router.get("/history", response_class=HTMLResponse)
async def history_page(
    request: Request,
    instance: str = "",
    action: str = "",
    setting: str = "",
    by: str = "",
    result: str = "",
    since: str = "",
    until: str = "",
    page: int = 1,
    actor: str = Depends(current_actor),
):
    store = request.app.state.history
    setting_value = Setting(setting) if setting in {s.value for s in Setting} else None
    since, until = _date_or_blank(since), _date_or_blank(until)
    filters = {
        "instance": instance or None,
        "action": action or None,
        "setting": setting_value,
        "actor": by if by in ACTOR_FILTERS else None,
        "failed": result == "failed",
        "since": since or None,
        "until": until or None,
    }
    total = store.timeline(**filters, limit=0)[1]
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(max(1, page), pages)
    rows, _ = store.timeline(**filters, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
    entries = [e for e in rows if isinstance(e, HistoryEntry)]
    return render(
        request,
        "history.html",
        entries=entries,
        rows=rows,
        page=page,
        pages=pages,
        total=total,
        f_instance=instance,
        f_action=action,
        f_setting=setting_value.value if setting_value else "",
        f_by=filters["actor"] or "",
        f_result="failed" if filters["failed"] else "",
        f_since=since,
        f_until=until,
        ACTOR_FILTERS=ACTOR_FILTERS,
        filtered=any(filters.values()),
        superseded=store.superseded([e.id for e in entries]),
        undone_at={e.undo_of: o.at for e in entries if e.undo_of and (o := store.get(e.undo_of))},
        **_pop_flash(request),
    )


@router.post(
    "/history/{entry_id}/undo", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)]
)
async def undo(request: Request, entry_id: int, actor: str = Depends(current_actor)):
    entry = request.app.state.history.get(entry_id)
    result = await request.app.state.runner.undo(entry_id, actor)
    # go back where the Undo was clicked: History, or a Revert's results
    back = urlparse(request.headers.get("referer") or "").path
    replicas = {f"/replicas/{r.name}" for r in request.app.state.cfg.replicas} | {"/revert-all"}
    if back not in replicas:
        back = "/history"
    _set_flash(request, back, undo_result=result, undo_instance=entry.instance if entry else None)
    return RedirectResponse(back, status_code=303)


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


# -- Setup -------------------------------------------------------------------------------


def _blank(i: int) -> dict:
    return {
        "i": i,
        "name": "",
        "url": "",
        "skip_verify": False,
        "insecure": False,
        "auto_revert": False,
        "result": None,
    }


def _section_from_form(form, i: int) -> tuple[dict, InstanceConfig | None]:
    """One Instance section of the Setup form. Returns its values to re-render, and the
    Instance, or None with section["result"] saying what's wrong."""
    sec = {
        "i": i,
        "name": str(form.get(f"name-{i}", "")).strip(),
        "url": str(form.get(f"url-{i}", "")).strip(),
        "skip_verify": bool(form.get(f"skip_verify-{i}")),
        "insecure": bool(form.get(f"insecure-{i}")),
        "auto_revert": i > 0 and bool(form.get(f"auto_revert-{i}")),  # Replicas only
        "result": None,
    }
    try:
        url = clean_url(sec["url"], sec["insecure"])
        parts = urlparse(url)
        if not parts.hostname:
            raise ValueError
        # the port keeps two Pi-holes on one host apart, as URL.host does in the browser
        host = f"{parts.hostname}:{parts.port}" if parts.port else parts.hostname
    except ValueError:
        if sec["url"].startswith("http://") and not sec["insecure"]:
            msg = (
                "This URL uses http://, which sends the password unencrypted. "
                "Use https://, or tick “Allow insecure HTTP”."
            )
        else:
            msg = "Enter the Pi-hole's address, starting with https://, like https://192.168.1.2"
        sec["result"] = ConnectionResult(False, msg)
        return sec, None
    sec["name"] = sec["name"] or host
    password = str(form.get(f"password-{i}", ""))
    try:
        inst = InstanceConfig(
            name=sec["name"],
            url=url,
            password=password or None,
            verify_tls=not sec["skip_verify"],
            allow_insecure_http=sec["insecure"],
            auto_revert=sec["auto_revert"],
        )
    except ValidationError as err:
        msg = err.errors()[0]["msg"].removeprefix("Value error, ")
        sec["result"] = ConnectionResult(False, msg)
        return sec, None
    return sec, inst


def _section_indexes(form) -> list[int]:
    return sorted({int(k[4:]) for k in form if k.startswith("url-") and k[4:].isdigit()})


def _render_setup(request: Request, sections: list[dict], error: str | None = None):
    prefill = request.app.state.setup_prefill
    return render(request, "setup.html", sections=sections, reentering=bool(prefill), error=error)


@router.get("/setup", response_class=HTMLResponse)
async def setup_page(request: Request, actor: str = Depends(current_actor)):
    prefill = request.app.state.setup_prefill
    if prefill:
        sections = [
            {
                **_blank(i),
                "name": p.name,
                "url": p.url,
                "skip_verify": not p.verify_tls,
                "insecure": p.allow_insecure_http,
                "auto_revert": p.auto_revert,
            }
            for i, p in enumerate(prefill)
        ]
    else:
        sections = [_blank(0), _blank(1)]
    return _render_setup(request, sections)


@router.get("/setup/section", response_class=HTMLResponse)
async def setup_section(request: Request, i: int, actor: str = Depends(current_actor)):
    return render(request, "_setup_section.html", s=_blank(max(1, i)))


@router.post("/setup/test", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def setup_test(request: Request, actor: str = Depends(current_actor)):
    form = await request.form()  # htmx sends the whole form; "test" names the section
    i = str(form.get("test", ""))
    if not i.isdigit() or int(i) not in _section_indexes(form):
        raise HTTPException(400, "Reload the page and try again.")
    sec, inst = _section_from_form(form, int(i))
    result = sec["result"] or await try_connection(inst, request.app.state.runner.client_factory)
    return render(request, "_setup_result.html", r=result)


@router.post("/setup", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def setup_finish(request: Request, actor: str = Depends(current_actor)):
    form = await request.form()
    parsed = [_section_from_form(form, i) for i in _section_indexes(form)]
    sections = [sec for sec, _ in parsed]
    if len(parsed) < 2 or parsed[0][0]["i"] != 0:
        return _render_setup(
            request,
            sections or [_blank(0), _blank(1)],
            "Enter the Primary and at least one Replica.",
        )
    seen_names: set[str] = set()
    seen_urls: set[str] = set()
    for sec, inst in parsed:
        if inst is None:
            continue
        if inst.name in seen_names:
            sec["result"] = ConnectionResult(
                False,
                f"Another Instance is already called {inst.name}. Give each one its own name.",
            )
        elif inst.url in seen_urls:
            sec["result"] = ConnectionResult(False, f"Another Instance already uses {inst.url}.")
        seen_names.add(inst.name)
        seen_urls.add(inst.url)
    to_try = [(sec, inst) for sec, inst in parsed if inst is not None and sec["result"] is None]
    results = await try_all([inst for _, inst in to_try], request.app.state.runner.client_factory)
    for (sec, _), result in zip(to_try, results, strict=True):
        sec["result"] = None if result.ok else result  # passwords aren't echoed back, so retest
    if any(sec["result"] for sec in sections):
        return _render_setup(
            request,
            sections,
            "Nothing was saved. Fix the Instances below, then enter their passwords again "
            "and test each one.",
        )

    instances = [inst for _, inst in parsed]
    request.app.state.setup_prefill = None
    await request.app.state.runner.replace_instances(
        lambda _: instances, request.app.state.instance_store.save
    )
    cfg = request.app.state.cfg
    _set_flash(request, "/", notice="Setup is done.", review=[r.name for r in cfg.replicas])
    return RedirectResponse("/", status_code=303)


# -- Managing Instances ------------------------------------------------------------------


def _manageable(request: Request) -> None:
    if request.app.state.instances_from_yaml:
        raise HTTPException(409, "These Instances are set in config.yml. Change them there.")


def _instance_or_404(request: Request, name: str) -> InstanceConfig:
    try:
        return request.app.state.cfg.instance(name)
    except KeyError:
        raise HTTPException(404, f"There's no Instance called {name}") from None


def _instance_from_form(request: Request, form) -> tuple[InstanceConfig | None, ConnectionResult]:
    """An Instance card's Add or Edit form, checked against the other Instances. Returns the
    Instance, or None and what's wrong. An Edit keeps the name, and a blank password keeps the
    stored one unless the URL changed (so it can't be sent to a new address unasked)."""
    indexes = _section_indexes(form)
    if len(indexes) != 1:
        raise HTTPException(400, "Reload the page and try again.")
    edit = str(form.get("edit", ""))
    old = _instance_or_404(request, edit) if edit else None
    sec, inst = _section_from_form(form, indexes[0])
    if inst is None:
        return None, sec["result"]
    if old:
        if inst.password is None and old.password is not None and inst.url != old.url:
            return None, ConnectionResult(
                False, "The URL changed, so enter the app password again."
            )
        inst = inst.model_copy(update={"name": old.name, "password": inst.password or old.password})
    for other in request.app.state.cfg.instances:
        if old and other.name == old.name:
            continue
        if other.name == inst.name:
            msg = f"Another Instance is already called {inst.name}. Give each one its own name."
            return None, ConnectionResult(False, msg)
        if other.url == inst.url:
            return None, ConnectionResult(False, f"Another Instance already uses {inst.url}.")
    return inst, ConnectionResult(True, "")


async def _change_instances(request: Request, change) -> None:
    await request.app.state.runner.replace_instances(change, request.app.state.instance_store.save)


def _record(request: Request, actor: str, instance: str, change: str, before=None, after=None):
    """One Instance change in History (task 40). Passwords are only ever "changed"."""
    request.app.state.history.record_change(
        SettingChange(None, datetime.now(UTC), actor, instance, change, before, after)
    )


def _on_off(value: bool) -> str:
    return "on" if value else "off"


def _record_edit(request: Request, actor: str, old: InstanceConfig, new: InstanceConfig):
    """A History row for each field an Edit changed."""
    if old.url != new.url:
        _record(request, actor, new.name, "URL", old.url, new.url)
    if old.verify_tls != new.verify_tls:
        before, after = _on_off(old.verify_tls), _on_off(new.verify_tls)
        _record(request, actor, new.name, "Verify TLS certificate", before, after)
    if old.allow_insecure_http != new.allow_insecure_http:
        before, after = _on_off(old.allow_insecure_http), _on_off(new.allow_insecure_http)
        _record(request, actor, new.name, "Allow insecure HTTP", before, after)
    if old.password != new.password:
        _record(request, actor, new.name, "App password", None, "changed")
    if old.auto_revert != new.auto_revert:
        _record(
            request, actor, new.name, "auto_revert_on" if new.auto_revert else "auto_revert_off"
        )


@router.post("/instances/test", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def instance_test(request: Request, actor: str = Depends(current_actor)):
    _manageable(request)
    inst, result = _instance_from_form(request, await request.form())
    if inst:
        result = await try_connection(inst, request.app.state.runner.client_factory)
    return render(request, "_setup_result.html", r=result)


@router.post("/instances", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def instance_save(request: Request, actor: str = Depends(current_actor)):
    """Add a Replica, or save an edited Instance. Nothing is saved unless it passes the test."""
    _manageable(request)
    form = await request.form()
    inst, result = _instance_from_form(request, form)
    if inst:
        result = await try_connection(inst, request.app.state.runner.client_factory)
    if not result.ok:
        return render(request, "_setup_result.html", r=result)
    edit = str(form.get("edit", ""))
    if edit:
        old = request.app.state.cfg.instance(edit)
        await _change_instances(request, lambda cur: [inst if i.name == edit else i for i in cur])
        _record_edit(request, actor, old, inst)
        _set_flash(request, "/", notice=f"Saved {inst.name}.")
    else:
        await _change_instances(request, lambda cur: [*cur, inst])
        _record(request, actor, inst.name, "Replica added", None, inst.url)
        _set_flash(request, "/", notice=f"Added {inst.name}.", review=[inst.name])
    return Response(headers={"HX-Redirect": "/"})


@router.post("/instances/move", dependencies=[Depends(verify_csrf)])
async def move_instances(request: Request, actor: str = Depends(current_actor)):
    """Copy config.yml's Instances, passwords included, into the database, so the UI manages
    them. config.yml is read-only, so the person removes them there; until then they're ignored."""
    if not request.app.state.instances_from_yaml:
        raise HTTPException(409, "These Instances are already managed here.")
    await _change_instances(request, lambda cur: cur)
    n = len(request.app.state.cfg.instances)
    _record(request, actor, "", "Instances managed in the UI", "config.yml", f"{n} Instances")
    request.app.state.instances_from_yaml = False
    request.app.state.yaml_ignored = True
    _set_flash(request, "/", notice="Your Instances are now managed here.")
    return RedirectResponse("/", status_code=303)


@router.post("/auto-revert/{name}", dependencies=[Depends(verify_csrf)])
async def set_auto_revert(request: Request, name: str, actor: str = Depends(current_actor)):
    """Turn Auto-revert on or off for one Replica, record it in History, then Check, so turning
    it on acts at once on the Drift the review showed."""
    _manageable(request)
    _replica_or_404(request, name)
    on = (await request.form()).get("auto_revert") == "on"
    if request.app.state.cfg.instance(name).auto_revert != on:
        await _change_instances(
            request,
            lambda cur: [
                i.model_copy(update={"auto_revert": on}) if i.name == name else i for i in cur
            ],
        )
        _record(request, actor, name, "auto_revert_on" if on else "auto_revert_off")
    back = urlparse(request.headers.get("referer") or "").path
    return RedirectResponse(back if back in ("/", f"/replicas/{name}") else "/", status_code=303)


@router.post(
    "/instances/{name}/primary", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)]
)
async def make_primary(request: Request, name: str, actor: str = Depends(current_actor)):
    """Swap the Primary with a Replica: there's always exactly one Primary."""
    _manageable(request)
    inst = _instance_or_404(request, name)
    old = request.app.state.cfg.primary
    if inst.name != old.name:
        new = inst.model_copy(update={"auto_revert": False})  # Auto-revert is for Replicas only
        await _change_instances(request, lambda cur: [new, *(i for i in cur if i.name != name)])
        _record(request, actor, "", "Primary", old.name, name)
        if inst.auto_revert:
            _record(request, actor, name, "auto_revert_off")
        _set_flash(
            request,
            "/",
            notice=f"{name} is now the Primary, and {old.name} is a Replica.",
            review=[r.name for r in request.app.state.cfg.replicas],
        )
    return RedirectResponse("/", status_code=303)


@router.post(
    "/instances/{name}/remove", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)]
)
async def remove_instance(request: Request, name: str, actor: str = Depends(current_actor)):
    """Stop watching a Replica. Its History is kept, as the audit record."""
    _manageable(request)
    _instance_or_404(request, name)
    cfg = request.app.state.cfg
    if name == cfg.primary.name:
        raise HTTPException(409, "Make another Instance the Primary before removing this one.")
    if len(cfg.replicas) == 1:
        raise HTTPException(409, "Plumb needs at least one Replica. Add another one first.")
    url = cfg.instance(name).url
    await _change_instances(request, lambda cur: [i for i in cur if i.name != name])
    _record(request, actor, name, "Replica removed", url, None)
    _set_flash(request, "/", notice=f"Removed {name}. Its History is kept.")
    return RedirectResponse("/", status_code=303)


# -- Settings (task 38) -------------------------------------------------------------------


def _settings_page(request: Request, error: str | None = None, status_code: int = 200, **extra):
    cfg = request.app.state.cfg
    return render(
        request,
        "settings.html",
        status_code=status_code,
        error=error,
        from_yaml=request.app.state.settings_from_yaml,
        yaml_settings=request.app.state.yaml_settings,
        yaml_ignored=request.app.state.settings_yaml_ignored,
        events=list(cfg.notifications.events.model_dump().items()),
        url_count=len(cfg.notifications.urls),
        min_interval=settings.MIN_INTERVAL,
        **extra,
        **_pop_flash(request),
    )


@router.get("/settings", response_class=HTMLResponse)
async def settings_view(request: Request, actor: str = Depends(current_actor)):
    return _settings_page(request)


def _save_settings(request: Request, actor: str, new: dict) -> None:
    """Store, apply and record new settings."""
    state = request.app.state
    old = settings.current(state.cfg)
    state.settings_store.save(new)
    settings.apply(state.cfg, new)
    state.runner.notifier.reconfigure(state.cfg.notifications, state.cfg.public_url)
    now = datetime.now(UTC)
    for label, before, after in settings.changes(old, new):
        state.history.record_change(SettingChange(None, now, actor, "", label, before, after))


@router.post("/settings/move", dependencies=[Depends(verify_csrf)])
async def settings_move(request: Request, actor: str = Depends(current_actor)):
    """Copy config.yml's settings into the database, so the Settings page can change them."""
    state = request.app.state
    if not state.settings_from_yaml:
        raise HTTPException(409, "These settings are already managed here.")
    state.settings_store.save(settings.current(state.cfg))
    state.settings_from_yaml = False
    state.settings_yaml_ignored = state.yaml_settings
    _set_flash(request, "/settings", notice="Your settings are now managed here.")
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)])
async def settings_save(request: Request, actor: str = Depends(current_actor)):
    state = request.app.state
    if state.settings_from_yaml:
        raise HTTPException(409, "These settings are set in config.yml. Manage them here first.")
    form = await request.form()
    new = settings.current(state.cfg)
    try:
        interval = int(str(form.get("check_interval_seconds", "")))
    except ValueError:
        interval = 0
    if interval < settings.MIN_INTERVAL:
        msg = (
            "The Check interval must be a whole number of seconds, "
            f"at least {settings.MIN_INTERVAL}."
        )
        return _settings_page(request, msg, 400)
    public_url = str(form.get("public_url", "")).strip().rstrip("/")
    if public_url and not public_url.startswith(("https://", "http://")):
        return _settings_page(request, "The public URL must start with https:// or http://.", 400)
    new["check_interval_seconds"] = interval
    new["public_url"] = public_url or None
    new["check_for_updates"] = bool(form.get("check_for_updates"))
    typed = [u.strip() for u in str(form.get("notification_urls", "")).splitlines() if u.strip()]
    if form.get("remove_urls"):
        new["notifications"]["urls"] = []
    elif typed:  # blank keeps the saved URLs, which are never shown back
        new["notifications"]["urls"] = typed
    new["notifications"]["events"] = {
        e: bool(form.get(f"event_{e}")) for e in new["notifications"]["events"]
    }
    _save_settings(request, actor, new)
    _set_flash(request, "/settings", notice="Saved.")
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/test", dependencies=[Depends(verify_csrf)])
async def settings_test(request: Request, actor: str = Depends(current_actor)):
    """Send a test to the saved URLs. Not recorded in History."""
    ok, message = await asyncio.to_thread(request.app.state.runner.notifier.send_test)
    _set_flash(request, "/settings", test_ok=ok, test_message=message)
    return RedirectResponse("/settings", status_code=303)


@router.post(
    "/settings/retention", response_class=HTMLResponse, dependencies=[Depends(verify_csrf)]
)
async def settings_retention(request: Request, actor: str = Depends(current_actor)):
    """Set how long History is kept. Deleting rows needs a second, explicit confirmation."""
    state = request.app.state
    if state.settings_from_yaml:
        raise HTTPException(409, "These settings are set in config.yml. Manage them here first.")
    form = await request.form()
    raw = str(form.get("history_retention_days", "")).strip()
    try:
        days = int(raw) if raw else None
    except ValueError:
        days = 0
    if days is not None and days < 1:
        return _settings_page(request, "Keep History for a whole number of days, at least 1.", 400)
    now = datetime.now(UTC)
    doomed = state.history.older_than(now - timedelta(days=days)) if days else 0
    if doomed and form.get("confirm") != "1":
        return _settings_page(request, retention_confirm={"days": days, "rows": doomed})
    new = settings.current(state.cfg)
    new["history_retention_days"] = days
    _save_settings(request, actor, new)
    deleted = state.history.prune(now - timedelta(days=days)) if days else 0
    state.runner.pruned_at = now if days else None
    notice = f"Saved. Deleted {deleted} older History rows." if deleted else "Saved."
    _set_flash(request, "/settings", notice=notice)
    return RedirectResponse("/settings", status_code=303)
