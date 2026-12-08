# Task 42: History retention

## Goal
History is kept forever, which was a documented shortcut. Let people keep it for a set number of days, without deleting anything by surprise.

## Files
- `src/plumb/config.py`, `settings.py`, `history.py`, `runner.py`, `web/routes.py`
- templates `settings.html`, `history.html`
- `README.md`, `CHANGELOG.md`, `docs/ROADMAP.md`, `docs/tasks/INTERFACES.md`, `docs/tasks/README.md`
- `tests/unit/test_settings.py`

## Behaviour
1. `history_retention_days` (at least 1; None keeps everything) in `config.yml`, and a managed Settings value (task 38), so it moves and wins in the same way.
2. `HistoryStore.older_than(cutoff)` counts and `prune(cutoff)` deletes rows in both `history` and `setting_changes`.
3. `Runner.prune_history()` runs after each Check, but deletes at most once a day.
4. The Settings page has its own History box and route (`POST /settings/retention`), because it deletes data. When the new period would delete rows, the first submit shows "deletes N older rows now" and a **Delete N rows and save** button. Only that second submit saves and prunes. Blank means forever.
5. The change is recorded in History (`History retention`, `forever → 30 days`). The History page says how long History is kept.
6. An Undo whose original row was deleted still works; the row just shows "of the earlier change".

## Decisions (maintainer, 2026-12-08)
- A Settings field, default forever, pruned once a day, setting changes included, with a warning showing how many rows will go.

## Tests
- prune counts and deletes only older rows, at most once a day
- the confirm step, the deletion, the History row and note; the main Settings form keeps the period; blank means forever
- 0 is refused; `config.yml` settings answer 409

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
