"""Authentication and security."""

import hmac
import hashlib
from datetime import timedelta
from typing import Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.middleware.sessions import SessionMiddleware


# =============================================================================
# CSRF Token
# =============================================================================

def generate_csrf_token() -> str:
    """Generate a new CSRF token."""
    import secrets
    return secrets.token_hex(32)


def validate_csrf_token(request: Request, stored_token: str | None) -> bool:
    """Validate CSRF token from request header."""
    if not stored_token:
        return False

    client_token = request.headers.get("X-CSRF-Token")
    if not client_token:
        return False

    # Use constant-time comparison to prevent timing attacks
    return hmac.compare_digest(stored_token, client_token)


# =============================================================================
# Login/Logout
# =============================================================================

async def login(request: Request, password: str, admin_password: str) -> Response:
    """Handle login. Returns 401 if wrong password."""
    import time

    # Rate limiting: wait 1 second on failed attempts
    last_attempt = request.session.get("last_login_attempt")
    if last_attempt and (time.time() - last_attempt) < 1.0:
        return Response(
            "Too many login attempts, please try again later.",
            status_code=429,
            headers={"X-Rate-Limit-Reset": str(int(time.time()))},
        )

    # Validate password using constant-time comparison
    if not hmac.compare_digest(password, admin_password):
        request.session["last_login_attempt"] = time.time()
        return Response(
            "Invalid credentials",
            status_code=401,
            headers={"X-Rate-Limit-Reset": str(int(time.time()) + 1)},
        )

    # Generate CSRF token and store in session
    csrf_token = generate_csrf_token()
    request.session["csrf_token"] = csrf_token
    request.session["is_authenticated"] = True
    request.session["actor"] = "admin"

    return Response(
        "",
        status_code=302,
        headers={"Location": "/"},
    )


async def logout(request: Request) -> Response:
    """Handle logout."""
    request.session.pop("csrf_token", None)
    request.session.pop("is_authenticated", None)
    request.session.pop("actor", None)

    return Response(
        "",
        status_code=302,
        headers={"Location": "/login"},
    )


# =============================================================================
# Session middleware wrapper
# =============================================================================

def create_session_middleware(app):  # noqa: F811
    """Create session middleware with proper configuration."""
    from starlette.middleware.sessions import SessionMiddleware as StarletteSessionMiddleware

    return StarletteSessionMiddleware(
        app,
        secret_key="DRIFT_SECRET_KEY",  # This should be injected properly
        max_age=timedelta(days=7),
        https_only=True,
        same_site="strict",
    )


# =============================================================================
# Protected route decorator
# =============================================================================

def require_auth(request: Request) -> Response | None:
    """Check if request is authenticated. Returns None if OK."""
    if not request.session.get("is_authenticated"):
        return Response(
            "Authentication required",
            status_code=302,
            headers={"Location": "/login"},
        )
    return None


def require_csrf(request: Request) -> Response | None:
    """Check CSRF token for POST requests."""
    if request.method != "POST":
        return None

    stored_token = request.session.get("csrf_token")
    if not validate_csrf_token(request, stored_token):
        return Response(
            "Invalid or missing CSRF token",
            status_code=403,
        )
    return None


# =============================================================================
# Health check (no auth required)
# =============================================================================

def health_check() -> dict[str, Any]:
    """Return minimal health info for Docker health checks."""
    return {"status": "ok"}