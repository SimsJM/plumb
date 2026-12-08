# Task 35: Say that CNAME writes restart DNS

## Goal
Pi-hole restarts its DNS (FTL) on every CNAME write: about 1.5 s with sessions kept, measured 2026-11-28. That's the complaint behind Nebula Sync #268, yet the README said "No disruption to DNS" and no review step mentioned it.

## Files
- `src/plumb/web/routes.py` (the `CNAME_NOTE` template global)
- templates `drift.html`, `revert_all.html`, `_undo.html`, `_auto_revert.html`
- `README.md`, `CHANGELOG.md`, `docs/tasks/README.md`
- `tests/unit/test_web.py`, `tests/unit/test_setup.py`

## Behaviour
1. One sentence, `CNAME_NOTE`: "CNAME writes restart <name>'s DNS for about 2 seconds each time. Clients retry, so most won't notice."
2. Shown only when the review includes a CNAME write, naming the Pi-hole that restarts: the Replica for Revert, the Primary for Promote, the Instance for Undo, every Replica concerned on Review Drift on every Replica, and the Replica when turning Auto-revert on.
3. The README's feature line becomes "Little disruption to DNS", with the exception stated.

## Decisions (maintainer, 2026-12-08)
- In every review step, not only the README.
- Auto-revert writes CNAMEs like any other Item.

## Tests
- only CNAME rows are marked; the Undo review shows the note
- turning Auto-revert on with CNAME Drift shows the note

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
