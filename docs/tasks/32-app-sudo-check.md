# Task 32: Say when app_sudo is off

## Goal
Test connection proved Plumb could read a Pi-hole, not write to it. With an app password and `webserver.api.app_sudo` off, Setup said Connected and the first Revert of a Local DNS or CNAME record failed. Say so up front.

## Files
- `src/plumb/pihole.py`, `setup.py`, `runner.py`, `web/routes.py`
- templates `_setup_result.html`, `_instances.html`
- `README.md`, `CHANGELOG.md`, `docs/API-NOTES.md`, `docs/tasks/README.md`
- `tests/fakes.py`, `tests/unit/test_pihole.py`, `test_setup.py`, `test_web.py`, `tests/integration/test_app_sudo.py` (new)

## Behaviour
1. `PiholeClient.config_writes_allowed()` reads `GET /api/config/webserver/api/app_sudo`. It never writes. True with no password or the main password (the login message doesn't mention `app`). None when Pi-hole doesn't say.
2. Test connection still passes, and adds a note when it's off. The Dashboard card shows the same note, from each Check's answer, so `config.yml` installs see it too.
3. Only Local DNS and CNAME records need it. The note names them.

## Decisions (maintainer, 2026-12-08)
- Read the setting; never probe with a write.
- Warn at Test connection and on the card. Don't flag Drift or change Auto-revert.

## Tests
- client: main password, app password with app_sudo on, off, and unknown; no password
- Setup's test result and the card show the note only for the Instance with it off
- integration: a real app password, with app_sudo off then on

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes, and the `integration` CI job passes.
