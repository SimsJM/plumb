# Task 19: Revert on every Replica

## Goal
Most Drift is a deliberate edit on the Primary that every Replica needs. Today the Revert form works on one Replica at a time, so you repeat the same Revert on each one. Add one action that Reverts the same Items on every Replica that has them as Drift.

## Files
- `src/plumb/runner.py`: `apply_all()`, or a loop over Replicas under the same lock, then one Check at the end
- `src/plumb/web/routes.py`: `POST /revert-all`
- `src/plumb/web/templates/dashboard.html`, plus a new template for the combined review if needed
- `src/plumb/mcp_server.py`: an optional `replica` argument on `revert`, where leaving it out means every Replica (only if this stays small)
- `tests/unit/test_runner.py`, route tests
- Docs: `README.md`, `docs/tasks/INTERFACES.md`

## Behaviour
- **The Dashboard** gets a "Review Drift on every Replica" view. It lists each Item that has Drift on two or more Replicas once, with the Replicas it affects.
- **Selection and review** work like the Drift view: tick Items, review the write plan per Replica, then confirm.
- **Conflicts** can be Reverted here too (Revert is always allowed). Promote isn't offered on this view.
- **Writes** go Replica by Replica in the order in the config. Each write is its own History entry and can be Undone on its own. If one Replica is unreachable, the others still run, and the result lists the failure.
- **The empty-Primary guard** (task 17) applies to each Replica.
- Gravity runs once per Replica whose blocklists changed, as today.

## Tests
- two Replicas with the same Drift: one action, two History entries, both In step afterwards
- one Replica unreachable: the other is written, the failure is reported
- the guard blocks a mass-delete on one Replica

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.

## Not in this task
- Auto-revert (task 20)
