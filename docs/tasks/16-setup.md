# Task 16: Setup in the UI

## Goal
On first install, guide a person through entering the Primary and one or more Replicas in the UI, testing each connection, and finishing Setup. No `config.yml` is needed. Decisions: ADR-0002, `GLOSSARY.md` (**Setup**), SPEC §3.1.

## Files
- `src/plumb/config.py`: `config.yml` optional; `primary`/`replicas` optional; `password_env` optional; `clean_url()` shared with Setup
- `src/plumb/setup.py`: `InstanceStore` (SQLite `instances` table, Fernet-encrypted passwords), `attach_stored_instances()`, `try_connection()` / `try_all()`
- `src/plumb/main.py`: build the store, attach stored Instances, the Setup gate middleware, `ConfigError` from `create_app` also stops startup cleanly
- `src/plumb/web/routes.py`: `GET /setup`, `GET /setup/section`, `POST /setup/test`, `POST /setup`
- `src/plumb/web/templates/`: `setup.html`, `_setup_section.html`, `_setup_result.html`
- `src/plumb/web/static/style.css`: the Setup section and `.notice-unreachable`
- `src/plumb/pihole.py`: send `""` when no password is set; `has_api_password` after login
- `src/plumb/runner.py`: the scheduler skips Checks until there's a Primary
- `src/plumb/mcp_server.py`: tools fail with "Plumb isn't set up yet"; Replica names read per call
- `pyproject.toml`: `cryptography` as a direct dependency
- `tests/unit/test_setup.py`, `tests/unit/test_config.py`, `tests/unit/test_pihole.py`, `tests/fakes.py`
- Docs: `README.md`, `docs/SPEC.md` §3, `.env.example`, `docker-compose.example.yml`

## Behaviour

**When Setup is offered**
- When there's no Primary in `config.yml` and none in the database, or when the stored passwords can't be decrypted. In the second case the page is pre-filled with names, URLs and TLS options, and only the passwords are blank.
- If both `config.yml` and the database have Instances, startup fails with `ConfigError`.
- While Setup is needed:
  - every page redirects to `/setup` (`HX-Redirect` for htmx); `/login`, `/logout`, `/healthz`, `/static/*` and `/mcp` are exempt
  - the scheduler runs no Checks
  - MCP tools raise `ToolError`
- Once there's a Primary, `/setup*` redirects to `/`.

**Page**
- Behind `current_actor`, so login is required with `auth: builtin`.
- **One form.** Section 0 is the Primary, sections 1+ are Replicas. "Add another Replica" fetches `/setup/section?i=N`, and each Replica section has a Remove button.
- **Fields per section:**
  - `url-N`
  - `name-N`: filled in from the URL's host (with the port, if any) by JS, and on the server when left blank
  - `password-N`: optional; blank means the Pi-hole has no API password
  - `skip_verify-N`, `insecure-N`: checkboxes
- **Help text** covers the app password path and `app_sudo`.
- **Finish setup** stays disabled until every section shows a pass. Editing a section clears its result.
- **Passwords stay out of the browser state.** They are never put in the session cookie and never echoed back into the HTML.

**Test connection (`POST /setup/test`, `test=N`)**
- Validates the URL. `http://` needs "Allow insecure HTTP".
- Then logs in and reads a full snapshot. Never writes.
- **Pass:** ✓, the counts per Shared setting, and the "no API password" warning when the Pi-hole let Plumb in without one.
- **Fail:** an Unreachable notice that says what failed and what to do, for each of these cases: didn't answer or TLS failed; rejected the password; needs a password; reading the settings failed.

**Finish (`POST /setup`)**
1. Needs section 0 and at least one Replica.
2. Names and URLs must be unique.
3. The server tests every Instance again, concurrently.
4. If anything fails, re-render with the errors and save nothing. Passwords must be entered again.
5. Otherwise, replace the `instances` rows in one transaction and fill `cfg.primary`/`cfg.replicas` in place (Runner and MCP hold the same `cfg`).
6. Clear the prefill, run the first Check, then 303 to `/`.

## Tests
- config: a missing, empty or directory `config.yml` gives defaults; replicas without a primary is an error; `password_env` is optional
- store: the password is encrypted at rest and comes back from `load`; no password is stored as null; a different key gives a prefill without passwords; both sources is an error; stored Instances load at startup
- `try_connection`: pass with counts, the no-password flag, unreachable, rejected password, needs a password
- pages: the gate redirects (plain and htmx), Setup needs login, the test endpoint passes and fails, Finish saves, runs the Check and goes home, Finish saves nothing when the re-test fails, duplicates and a missing Replica are refused
- MCP: tools say Setup is needed
- pihole: no password sends `""` and reports `has_api_password` False

## Not in this task
- Editing Instances after Setup (v0.2, "Managing Instances in the UI after Setup")
- Setup over MCP (ROADMAP, Agents)
- Uploading a `ca_cert` (YAML only)
