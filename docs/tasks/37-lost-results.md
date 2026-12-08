# Task 37: Say when results were lost to a restart

## Goal
Revert, Promote and Undo results are kept in memory between the POST and the page it redirects to. A restart in that moment showed nothing, as if the action hadn't run.

## Files
- `src/plumb/web/routes.py`, `src/plumb/web/templates/base.html`
- `CHANGELOG.md`, `docs/tasks/README.md`, `tests/unit/test_web.py`

## Behaviour
1. The session holds the results' token and the page they're for.
2. If that page loads and the results are gone, it says "Plumb restarted before showing the results of your last action. Every write is in History", once.
3. Results stay in memory. Rebuilding them from History was rejected, because skipped failures (the Pi-hole stopped answering, or a group must be Reverted first) are never recorded there.

## Decisions (maintainer, 2026-12-08)
- Say the results were lost, rather than storing them in the database.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
