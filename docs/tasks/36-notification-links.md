# Task 36: A link per Replica in notifications

## Goal
A Drift or Auto-revert notification covering several Replicas linked once, to the Dashboard. Link each Replica to its own page, as a one-Replica notification already does.

## Files
- `src/plumb/notify.py`, `tests/unit/test_notify.py`, `CHANGELOG.md`, `docs/tasks/README.md`

## Behaviour
1. `_path(event, instance)` is the one place that decides where a notification about one Instance links: the Replica page for Drift events, or History filtered to it and actor `auto` for `auto_reverted`.
2. A grouped notification puts each Replica's link under its own line, and adds no Dashboard link at the end.

## Decisions (maintainer, 2026-12-08)
- Fix it (one of the small audit items).

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
