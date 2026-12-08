# Task 33: Select all Drift

## Goal
Applying one Primary edit by hand meant ticking **All** in every Shared setting it touched, then Revert, then confirm. Make selecting everything one tick.

## Files
- `src/plumb/web/templates/drift.html`
- `CHANGELOG.md`, `docs/tasks/README.md`
- `tests/unit/test_web.py`

## Behaviour
1. Above the tables: **Select all N Drift**, with "(Conflicts excluded)" when there are any. It ticks every Item except Conflicts, across all Shared settings.
2. It needs JavaScript, so it's hidden until the script runs. It stays ticked only while every non-Conflict Item is ticked.
3. The per-setting **All** boxes and the review step are unchanged.

## Decisions (maintainer, 2026-12-08)
- One checkbox, not a separate "Revert all" button.
- Review Drift on every Replica keeps listing only Items with Drift on two or more Replicas.

## Tests
- the box shows the count across Shared settings

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
