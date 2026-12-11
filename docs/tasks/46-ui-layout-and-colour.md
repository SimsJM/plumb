# Task 46: Layout and colour fixes from the UI review

## Goal
Smaller layout and colour problems found in the 2026-12-08 UI review. Not started.

## Files
- templates `_instances.html`, `drift.html`, `_auto_revert.html`, `history.html`; `src/plumb/web/static/style.css`

## Behaviour
1. **"Replicas in step" tile:** green only when every Replica is in step, and neutral or Drift-coloured otherwise. Today "0 / 2" shows green, which breaks the rule that colour means In step. Consider coloured numbers on white instead of solid blocks.
2. **Replica page header:** fold Auto-revert, the History link, the config.yml note and Last Check into one compact block. Today they push the Drift down about 330px on desktop and 550px on a phone. Hide "See what Auto-revert changed" while Auto-revert is off and has nothing in History.
3. **Select all Drift:** move it next to the Revert and Promote buttons.
4. **Drift tables:** fixed, matching column widths across the Shared setting tables.
5. **Pinned action bar:** check in a real browser that it never covers table rows. If it does, give it a background or the table some bottom padding.
6. **History filters:** line the From and To date fields up with the dropdowns. Consider ISO date entry, to match the UTC times shown.
7. **config.yml installs:** say "Set in config.yml" and offer the move once, not on every Replica card.
8. **Phone:** show each Drift row's state badge first, so a list can be scanned.
9. **Dark mode:** make empty Settings inputs easier to see.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes, and fresh screenshots confirm each item.
