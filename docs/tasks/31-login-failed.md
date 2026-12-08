# Task 31: Login failed, not Unreachable

## Goal
On 2026-11-27 the Primary rejected Plumb's app password and Checks were skipped for about 2.5 hours. Plumb now alerts, but it says the Pi-hole "didn't answer. Check that its API is reachable", which sends you to debug the network. Name the real cause.

## Files
- `src/plumb/pihole.py`, `diff.py`, `runner.py`, `notify.py`, `config.py`, `setup.py`, `mcp_server.py`
- `src/plumb/web/routes.py`, templates `_instances.html`, `dashboard.html`, `drift.html`
- `GLOSSARY.md`, `README.md`, `CHANGELOG.md`, `docs/tasks/INTERFACES.md`, `docs/tasks/README.md`
- `tests/fakes.py`, `tests/unit/test_notify.py`, `test_runner.py`, `test_web.py`, `test_setup.py`

## Behaviour
1. `LoginFailed(PiholeError)` is raised when `/api/auth` rejects the password.
2. A new status, `login_failed`, shows as **Login failed** with Unreachable's colour, since both mean no snapshot this Check. `DOWN` lists both, and every place that treated Unreachable as "Drift unknown" uses it.
3. The messages on the Dashboard (Primary and Replica), the Replica page, the Setup review list and the notification all say the password was rejected, and say where to fix it: Edit on the Dashboard, or `.env` for `config.yml` Instances.
4. A new `login_failed` event, on by default. A change between Unreachable and Login failed notifies again. Recovering from either sends `instance_recovered`.
5. The summary tile and screen-reader summary say "not Checked", which is true for both.

## Decisions (maintainer, 2026-12-08)
- A separate status with its own word, not only new wording.
- Its own event, so it can be switched separately.

## Tests
- transitions between ok, Unreachable and Login failed
- a rejected password on the Primary and on a Replica gives `login_failed` and the right notifications
- Dashboard and Replica page wording

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
