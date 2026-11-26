"""Built-in login (or none behind a proxy), signed session cookies, CSRF on every POST."""

from __future__ import annotations

import asyncio
import hmac
import secrets

from fastapi import Request
from fastapi.responses import RedirectResponse, Response

from .config import AppConfig

SESSION_COOKIE = "plumb_session"
SESSION_MAX_AGE = 7 * 24 * 3600


class LoginRequired(Exception):
    """Raised by current_actor; turned into a redirect (or HX-Redirect) by main.py."""


class CsrfFailed(Exception):
    """Raised by verify_csrf; turned into a 403 by main.py."""


def _cfg(request: Request) -> AppConfig:
    return request.app.state.cfg


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = request.session["csrf"] = secrets.token_urlsafe(32)
    return token


def current_actor(request: Request) -> str:
    if _cfg(request).auth == "none":
        csrf_token(request)
        return "anonymous"
    if request.session.get("user") == "admin":
        return "admin"
    raise LoginRequired


async def verify_csrf(request: Request) -> None:
    expected = request.session.get("csrf", "")
    sent = request.headers.get("X-CSRF-Token")
    if sent is None:
        form = await request.form()
        sent = form.get("csrf_token", "")
    if not expected or not hmac.compare_digest(str(sent).encode(), expected.encode()):
        raise CsrfFailed


def login_required_response(request: Request) -> Response:
    if request.headers.get("HX-Request"):
        return Response(status_code=401, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


async def check_password(request: Request, password: str) -> bool:
    admin = _cfg(request).admin_password
    ok = admin is not None and hmac.compare_digest(
        password.encode(), admin.get_secret_value().encode()
    )
    if ok:
        request.session.clear()
        request.session["user"] = "admin"
        request.session["csrf"] = secrets.token_urlsafe(32)
    else:
        # shortcut: a 1s delay is the only brute-force defence; add rate limiting if exposed widely
        await asyncio.sleep(1)
    return ok
