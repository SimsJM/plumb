# Task 07: Revert and Promote

## Goal
Apply a user's selected Drift: **Revert** (make the Replica match the Primary) or **Promote** (make the Primary match the Replica). Record every Item in History. See INTERFACES.md → apply.py `apply_action`.

## Files
- `src/drift_catcher/apply.py`
- `tests/fakes.py`: `FakePihole`, an in-memory stand-in for `PiholeClient`
- `tests/unit/test_apply.py`
- Read only: `config.py`, `items.py`, `pihole.py`, `diff.py`, `history.py`

## FakePihole (tests/fakes.py)
- Has the same async methods as `PiholeClient`, backed by a `Snapshot` dict.
- `snapshot()` returns a deep copy.
- It records every call in `self.calls`.
- It can be told to raise on a given Item, or to be unreachable.
- Tests also use a factory, `fake_factory(fakes: dict[str, FakePihole]) -> ClientFactory`, which returns the fake for an Instance's name.

## Algorithm for `apply_action`
1. **Re-read first.** Open clients for the Primary and the Replica. Take fresh snapshots and run `diff.compare` on them.
2. For each `(setting, key)` in `selected`:
   - If the fresh Drift for that key differs from `seen[(setting, key)]` (compare kind, primary_state and replica_state), skip it with `ok=False, message="changed since you looked; run a Check"`.
   - If it's no longer Drift at all, skip it with `ok=True, message="already in sync"`.
3. **Promote refuses Conflicts.** If `action == "promote"` and `seen[...]` has `conflict=True`, fail that Item with `"Conflict: revert only"`. Don't trust the UI to prevent this.
4. **Work out the operation for each Item.** The **target** is the Replica for a Revert and the Primary for a Promote. The **desired** state is `primary_state` for a Revert and `replica_state` for a Promote.
   - desired is `None` → `delete`
   - the target lacks the Item → `create`
   - otherwise → `update`
5. **Order the operations:**
   - GROUPS creates and updates first
   - then all other Settings, in enum order
   - GROUPS deletes last
6. **Missing groups.** Before writing an Item that has `groups`, check that every group name exists on the target, or is being created earlier in this same action. If not, fail it with `"promote/revert group <name> first"`.
7. **Execute each operation.** Catch `PiholeError` and `InstanceUnreachable` for each Item and record them as failures. An `InstanceUnreachable` stops the remaining operations: mark them failed with `"<instance> unreachable"`.
8. **Record History.** Write one `HistoryEntry` per attempted Item, with `before` = the target's state before the write and `after` = desired, plus `ok` and `error`. Skipped Items (step 2) and refused Items (step 3) are **not** recorded.
9. **Return** `(results, gravity_needed)`. `gravity_needed` holds the target name if any BLOCKLISTS write succeeded.

## Tests (all with FakePihole and a real HistoryStore on `tmp_path`)
- Reverting MISSING, EXTRA and CHANGED gives the Replica the Primary's state.
- Promoting EXTRA gives the Primary the Item.
- Promoting a Conflict is refused, and nothing is written.
- **Changed since you looked:**
  - The fake's state changes between `seen` and the apply → skipped.
  - Already in sync → ok, not recorded.
- **Ordering:**
  - A Revert that needs a new group creates the group before the blocklist that uses it.
  - Group deletes come last.
- A missing group that isn't selected → a clear failure.
- One Item raising `PiholeError` → the others still apply, and the failure is recorded.
- Unreachable part-way → the remaining Items are failed.
- `gravity_needed` is set only when a blocklist write succeeded.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
