# Task 08: Undo

## Goal
Undo a History entry by writing its `before` state back, but only when nothing has changed since. See INTERFACES.md → apply.py `undo_entry`. (Gravity runs are triggered by the Runner in task 10. This task only reports which Instances need them.)

## Files
- `src/drift_catcher/apply.py` (add `undo_entry`)
- `tests/unit/test_undo.py`
- Read only: `tests/fakes.py`, `history.py`, `items.py`

## Algorithm for `undo_entry(entry_id, ...)`
1. Load the entry. If it doesn't exist → `ok=False, "History entry not found"`. If the entry's `ok` is false → `ok=False, "cannot undo a failed change"`.
2. Open a client for `entry.instance` and read the current state of `(entry.setting, entry.item_key)`. The result is an `Item` or `None`.
3. **The guard.** If the current state isn't equal to `entry.after`, refuse with `ok=False, message="changed since; review the current Drift instead"`. Write nothing and record nothing.
4. **Write `entry.before`:**
   - `None` → delete
   - the Item doesn't currently exist → create
   - otherwise → update
   - Apply the same missing-group check as task 07, step 6.
5. **Record History:** a new `HistoryEntry` with `action="undo"`, `undo_of=entry_id`, `before` = the current state, `after` = `entry.before`, and the actor, ok and error.
6. **Return** `(result, {"<instance>"} if a BLOCKLISTS write succeeded else set())`.

An Undo entry can itself be undone, because its own `before` and `after` make that work without special handling.

## Tests (FakePihole + HistoryStore on `tmp_path`)
- Undoing a Revert that created an Item deletes it.
- Undoing a Revert that deleted an Item recreates it.
- Undoing an update restores the old fields.
- **The guard:** after the change, edit the Item on the fake, then undo → refused, nothing written, nothing recorded.
- Undoing an Undo restores the state after the original change.
- A failed entry or an unknown ID → a clear failure.
- Undoing a Promote writes to the Primary.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
