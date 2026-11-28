# Task 20: Auto-revert

## Goal
The ROADMAP v0.2 item, and the most important one: without it, Plumb is more work day to day than Nebula Sync. When switched on for a Replica, Plumb Reverts that Replica's plain Drift after each Check, without a person reviewing it. Conflicts and Promotes still wait for a person. See `GLOSSARY.md` (**Auto-revert**).

## Depends on
Task 17 (empty-Primary guard). Task 18 is also worth doing first, or Auto-revert will send a notification for each Replica.

## Files
- `src/plumb/config.py`: `auto_revert: bool = False` on `InstanceConfig` (Replicas only; an error if set on the Primary)
- `src/plumb/setup.py`, setup templates: an "Auto-revert" checkbox per Replica in Setup, stored with the Instance
- `src/plumb/runner.py`: after a Check, Auto-revert each opted-in Replica, then Check again
- `src/plumb/notify.py`: a new `auto_reverted` event, switchable like the others
- `src/plumb/web/templates/`: the Dashboard and Drift view show "Auto-revert on" for that Replica
- `tests/unit/test_runner.py`, `tests/unit/test_config.py`, `tests/unit/test_setup.py`
- Docs: `README.md` (config table, Features), `config.example.yml`, `docs/SPEC.md`, `docs/tasks/INTERFACES.md`, `docs/ROADMAP.md` (mark it done)

## Behaviour
- **What it Reverts:** only Drift that isn't a Conflict, and only when the Primary answered in this Check (not `stale`).
- **The guard:** if a Revert would be a mass-delete (task 17), Auto-revert skips that whole Shared setting for that Replica, leaves it as Drift and sends the `auto_reverted` notification saying why.
- **History:** each Revert is written with actor `auto`, and Undo works as for any other entry.
- **Loops:** if the same Drift comes back on the next Check after an Auto-revert, something else is writing to that Replica. Don't Revert it a third time. Leave it as Drift and notify once, pointing to the Troubleshooting entry "A Drift keeps coming back after a Revert".
- **Locking and gravity:** it runs under the Runner's lock, and gravity is triggered as for a manual Revert.
- **Notifications:** `drift_found` isn't sent for Drift that Auto-revert cleared in the same cycle. One `auto_reverted` per Check lists what changed.

## Tests
- plain Drift on an opted-in Replica is Reverted, with actor `auto`
- Conflicts are left alone
- a Replica that isn't opted in is left alone
- a stale Primary means no writes
- a mass-delete is skipped and notified
- Drift that comes straight back stops after one retry
- config: `auto_revert` on the Primary is a `ConfigError`

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes, and `uv run pytest tests/integration` passes when Docker is available.

## Not in this task
- A schedule separate from the Check interval
- Auto-promote
