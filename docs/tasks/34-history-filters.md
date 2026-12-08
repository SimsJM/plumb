# Task 34: History filters

## Goal
Auto-revert and agents write without a person clicking, so History is how you check them. It could filter by Instance, Action and Shared setting, but not by who made the change, whether it failed, or when.

## Files
- `src/plumb/history.py`, `src/plumb/notify.py`, `src/plumb/web/routes.py`
- templates `history.html`, `_auto_revert.html`
- `CHANGELOG.md`, `docs/tasks/README.md`
- `tests/unit/test_web.py`, `tests/unit/test_notify.py`

## Behaviour
1. **Actor:** You (actors `admin` and `anonymous`), Agent (MCP), or Auto-revert. Query parameter `by`.
2. **Result: Failed:** only writes with `ok = 0`. Setting changes never fail, so this filter hides them.
3. **From / To:** UTC dates, both days included. A malformed date is ignored, never an error.
4. Instance, Actor and dates match setting changes too. Action, Shared setting and Failed match writes only.
5. Pages keep every filter.
6. A Replica's page links to **See what Auto-revert changed on <name>** (`/history?instance=<name>&by=auto`). The `auto_reverted` notification links there, or to `/history?by=auto` when it covers several Replicas.

## Decisions (maintainer, 2026-12-08)
- All three filters: Actor, Failed, date range.
- Link Auto-revert to its History from the Replica page and the notification.

## Tests
- counts per actor, failed, and date range; page filtering; a bad date is ignored
- the Replica page link and both notification links

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
