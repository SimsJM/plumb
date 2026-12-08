# Task 30: Auto-revert switch

## Goal
Auto-revert answers the biggest complaint about review-first syncing (about 8 clicks per Primary edit, where Nebula Sync needs none), but switching it took Edit, a tick, Test connection and Save, and was impossible for `config.yml` Instances. Make it one click where the Drift is, and record it.

## Files
- `src/plumb/history.py`, `src/plumb/web/routes.py`
- `src/plumb/web/templates/_auto_revert.html` (new), `drift.html`, `_instances.html`, `history.html`
- `src/plumb/web/static/style.css`
- `README.md`, `CHANGELOG.md`, `docs/tasks/INTERFACES.md`, `docs/tasks/README.md`
- `tests/unit/test_setup.py`

## Behaviour
1. **Where.** Each Replica's page shows `Auto-revert: On/Off` with what it does, and a button to change it. Its Dashboard card shows the same state and button. No toggle component exists in the design system, so this uses Button.
2. **Turning on with Drift** reviews first: the writes it will make now (Conflicts excluded and counted), then **Turn on and Revert N Items**. On the card, **Turn on** links to that review. With no Drift, or turning off, it's one click.
3. **Acts at once.** Saving runs a Check, so the reviewed writes happen immediately, recorded with actor `auto`.
4. **Recorded.** A `setting_changes` table records who turned it on or off. History shows these rows mixed with writes, with **Setting change** in the Action filter. An Action or Shared setting filter otherwise shows writes only. A change to the same state records nothing.
5. `config.yml` Instances: the switch says where to change it and points to Manage these in the UI (task 29). `POST /auto-revert/{name}` answers 409.

## Decisions (maintainer, 2026-12-08)
- On the Replica page and its card.
- Turning on reviews the current Drift, then applies it with a Check.
- Recorded in History, as the first setting change History holds.

## Tests
- turning on reviews the Drift, Reverts it, and History shows the change
- off is one click; a repeated state records nothing; filters split writes and changes
- `config.yml` Instances can't be switched

## Not in this task
- Setting changes in the MCP `list_history` tool
- Recording other Instance edits (URL, TLS, Make Primary) in History

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
