"""App factory and entry point."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.routing import Route

from . import settings
from .auth import (
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    CsrfFailed,
    LoginRequired,
    login_required_response,
)
from .config import AppConfig, ConfigError, load_config, startup_warnings
from .history import HistoryStore
from .notify import Notifier
from .runner import Runner
from .settings import SettingsStore
from .setup import InstanceStore, attach_stored_instances
from .updates import watch_for_updates

log = logging.getLogger("plumb")
STATIC = Path(__file__).parent / "web" / "static"


def create_app(
    cfg: AppConfig | None = None, runner: Runner | None = None, start_scheduler: bool = True
) -> FastAPI:
    cfg = cfg or load_config()
    store = InstanceStore(cfg.database, cfg.secret_key.get_secret_value())
    from_yaml = cfg.primary is not None
    yaml_ignored = from_yaml and store.has_any()
    if yaml_ignored:
        from_yaml = False
        log.warning(
            "config.yml lists Instances, but Plumb uses the ones managed in the UI. "
            "Remove primary: and replicas: from config.yml."
        )
    setup_prefill = attach_stored_instances(cfg, store)
    settings_store = SettingsStore(cfg.database, cfg.secret_key.get_secret_value())
    yaml_settings = sorted(cfg.model_fields_set & set(settings.MANAGED))
    stored_settings = settings_store.load()
    if stored_settings is not None:
        settings.apply(cfg, stored_settings)
        if yaml_settings:
            log.warning(
                "config.yml sets %s, but Plumb uses the values saved on Settings. Remove them "
                "from config.yml.",
                ", ".join(yaml_settings),
            )
    for warning in startup_warnings(cfg):
        log.warning(warning)
    if runner is None:
        history = HistoryStore(cfg.database)
        runner = Runner(cfg, history, Notifier(cfg.notifications, cfg.public_url))

    servers = {}  # bearer token -> the MCP server it reaches
    mcp_app = None
    if cfg.mcp_token or cfg.mcp_read_token:
        from .mcp_server import build_mcp, mcp_asgi_app

        if cfg.mcp_token:
            servers[cfg.mcp_token.get_secret_value()] = build_mcp(cfg, runner)
        if cfg.mcp_read_token:
            servers[cfg.mcp_read_token.get_secret_value()] = build_mcp(cfg, runner, writes=False)
        mcp_app = mcp_asgi_app(servers)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(runner.run_forever()) if start_scheduler else None
        updates = asyncio.create_task(watch_for_updates(app.state)) if start_scheduler else None
        async with contextlib.AsyncExitStack() as stack:
            for server in servers.values():
                await stack.enter_async_context(server.session_manager.run())
            yield
        for t in (task, updates):
            if t:
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await t

    app = FastAPI(title="Plumb", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.cfg = cfg
    app.state.update = None  # a newer release, once watch_for_updates finds one
    app.state.runner = runner
    app.state.history = runner.history
    app.state.instance_store = store
    app.state.instances_from_yaml = from_yaml  # config.yml is read-only: no UI edits
    app.state.yaml_ignored = yaml_ignored  # config.yml still lists Instances the UI now manages
    app.state.settings_store = settings_store
    # Settings: from config.yml (read-only until moved), or saved on the Settings page
    app.state.settings_from_yaml = stored_settings is None and bool(yaml_settings)
    app.state.yaml_settings = yaml_settings
    app.state.settings_yaml_ignored = yaml_settings if stored_settings is not None else []
    app.state.setup_prefill = setup_prefill  # Instances whose passwords must be entered again
    app.add_middleware(
        SessionMiddleware,
        secret_key=cfg.secret_key.get_secret_value(),
        session_cookie=SESSION_COOKIE,
        same_site="strict",
        https_only=bool(cfg.public_url and cfg.public_url.startswith("https://")),
        max_age=SESSION_MAX_AGE,
    )

    @app.middleware("http")
    async def _reload_stale_tab(request: Request, call_next):
        # A tab loaded before a deploy has old CSS/JS; its next page change is a full load instead.
        from .web.routes import BUILD

        sent = request.headers.get("X-Plumb-Build")
        if request.method == "GET" and request.headers.get("HX-Boosted") and sent and sent != BUILD:
            return Response(
                status_code=200,
                headers={
                    "HX-Redirect": str(request.url.path)
                    + (f"?{request.url.query}" if request.url.query else "")
                },
            )
        return await call_next(request)

    @app.middleware("http")
    async def _setup_gate(request: Request, call_next):
        # Until Setup is finished, every page leads to it; afterwards Setup leads home.
        path = request.url.path
        if path.startswith(("/static/", "/mcp")) or path in ("/login", "/logout", "/healthz"):
            return await call_next(request)
        on_setup = path == "/setup" or path.startswith("/setup/")
        if cfg.primary is None and not on_setup:
            target = "/setup"
        elif cfg.primary is not None and on_setup:
            target = "/"
        else:
            return await call_next(request)
        if request.headers.get("HX-Request"):
            return Response(status_code=200, headers={"HX-Redirect": target})
        return RedirectResponse(target, status_code=303)

    @app.exception_handler(LoginRequired)
    async def _login(request: Request, exc: LoginRequired):
        return login_required_response(request)

    @app.exception_handler(CsrfFailed)
    async def _csrf(request: Request, exc: CsrfFailed):
        return error_page(request, 403, "The form expired", "Reload the page and try again.")

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith(("/mcp", "/static", "/healthz")):
            return await http_exception_handler(request, exc)  # machine clients keep JSON
        if exc.status_code == 404:
            detail = exc.detail if exc.detail != "Not Found" else "There's no page at this address."
            response = error_page(request, 404, "Not found", detail)
        elif exc.status_code == 405:
            response = error_page(
                request,
                405,
                "Nothing to show here",
                "This address only takes a form. Go back and use the button on the page.",
            )
        else:
            response = error_page(request, exc.status_code, "That didn't work", str(exc.detail))
        response.headers.update(exc.headers or {})
        return response

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():  # browsers ask for this path before reading the page's <link>
        return RedirectResponse("/static/favicon.svg", status_code=301)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    if mcp_app is not None:
        app.router.routes.append(Route("/mcp", endpoint=mcp_app, methods=["GET", "POST", "DELETE"]))

    from .web.routes import error_page, router

    app.include_router(router)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def run(argv: list[str] | None = None) -> None:
    check = "--check" in (sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per Pi-hole request is noise
    try:
        cfg = load_config()
        app = create_app(cfg)
    except ConfigError as err:
        print(f"Plumb can't start: {err}", file=sys.stderr)
        sys.exit(2)
    if check:
        # Unreadable stored passwords aren't fatal: startup opens Setup to enter them again.
        if app.state.setup_prefill is not None:
            print(
                "Warning: stored passwords can't be read (PLUMB_SECRET_KEY changed?); "
                "Plumb will start in Setup.",
                file=sys.stderr,
            )
        print("Plumb config OK")
        return
    import uvicorn

    uvicorn.run(app, host=cfg.bind, port=8080, proxy_headers=True)
