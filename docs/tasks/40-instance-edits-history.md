# Task 40: Record Instance changes in History

## Goal
History recorded writes, Auto-revert switches and Settings edits, but not changes to the Instances themselves. Adding a Replica, changing a URL or swapping the Primary left no trace.

## Files
- `src/plumb/web/routes.py`, `src/plumb/web/templates/history.html`
- `CHANGELOG.md`, `docs/tasks/README.md`, `tests/unit/test_setup.py`

## Behaviour
Each is a Setting change row (`SettingChange`) with the actor:
1. **Add:** `Replica added`, before none, after the URL.
2. **Edit:** one row per changed field: `URL`, `Verify TLS certificate` (on/off), `Allow insecure HTTP` (on/off), `App password` (after "changed", never the value), and Auto-revert as `auto_revert_on`/`auto_revert_off`.
3. **Make Primary:** `Primary`, old name → new name, with no Instance. If the new Primary had Auto-revert on, also `auto_revert_off`, since a Primary can't Auto-revert.
4. **Remove:** `Replica removed`, before the URL.
5. **Manage these in the UI:** `Instances managed in the UI`, `config.yml` → `N Instances`, with no Instance.
6. History shows an empty before or after as "—".

## Decisions (maintainer, 2026-12-08)
- Record every Instance change, field by field, with passwords only as "changed".

## Tests
- add, edit (TLS, password, Auto-revert), Make Primary and remove make the expected rows in order; the page never shows the password
- the move from `config.yml` is recorded

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
