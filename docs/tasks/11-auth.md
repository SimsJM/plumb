# Task 11: Auth and security

## Goal
Built-in login (or none behind a reverse proxy), signed session cookies, and CSRF protection for every POST.

## Files
- `src/drift_catcher/auth.py`
- `src/drift_catcher/main.py` (wire the middleware and dependencies)
- `tests/unit/test_auth.py`
- Read only: `config.py`

## Rules
- **Sessions:** use Starlette `SessionMiddleware` with:
  - `secret_key = cfg.secret_key`
  - `session_cookie="drift_session"`
  - `same_site="strict"`
  - `https_only = cfg.public_url is not None and cfg.public_url.startswith("https://")`
  - `max_age=7 days`
- **`auth: builtin`:**
  - `POST /login` with form field `password`. Compare it to `cfg.admin_password` using `hmac.compare_digest` on UTF-8 bytes.
  - **Success:** clear the session, set `session["user"] = "admin"` and a new `session["csrf"] = secrets.token_urlsafe(32)`, then redirect 303 to `/`.
  - **Failure:** `await asyncio.sleep(1)`, then re-render the login form with "Wrong password" and status 401.
  - `POST /logout` clears the session and redirects to `/login`.
- **`auth: none`:** every request acts as `"anonymous"`. The CSRF token is still created on first visit and stored in the session.
- **`current_actor` dependency:**
  - Returns `"admin"` or `"anonymous"`.
  - If `auth: builtin` and nobody is logged in: browser requests redirect 303 to `/login`, and htmx requests (header `HX-Request`) get a 401 with the header `HX-Redirect: /login`.
- **`verify_csrf` dependency:** runs on every POST except `/login`. It reads the `X-CSRF-Token` header, or the form field `csrf_token`, and compares it to the session token with `hmac.compare_digest`. A mismatch or missing token → 403.
- **Exempt from auth:** `/login`, `/healthz` and `/static/*`.
- **Templates:** expose a `csrf_token` value to every template context. Task 12 adds `hx-headers` with it to the `<body>`.
- **Never** log the submitted password or the session contents.

Login rate limiting beyond the 1s delay is out of scope. Add a `# shortcut:` comment saying so.

## Tests (TestClient, with a fake runner so no Pi-hole is involved)
- With built-in login:
  - An unauthenticated `GET /` → 303 to `/login`.
  - An htmx request → 401 with `HX-Redirect`.
  - A wrong password → 401.
  - The right password → 303, and the session cookie works.
  - A POST without a CSRF token → 403. A POST with the token → passes.
- With no login:
  - `GET /` is allowed.
  - A POST without CSRF → 403.
- `/healthz` needs no auth.
- Logout clears the session.

The protected routes don't exist until task 12. Add a temporary `GET /` and `POST /_test` in the tests only, by registering routes on the app inside the test.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
