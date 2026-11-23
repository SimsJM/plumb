# Task 05: Check (Drift and Conflicts)

## Goal
Pure comparison logic: find the Drift between a Replica and the Primary, and mark Conflicts (see INTERFACES.md → diff.py). No network and no I/O.

## Files
- `src/drift_catcher/diff.py`
- `tests/unit/test_diff.py`
- Read only: `items.py`

## Rules

**`compare(primary, replica_name, replica)`**
- For every Setting, and every Key in the union of both snapshots' keys for that Setting:
  - **MISSING:** on the Primary only. `primary_state` is the Item, `replica_state` is `None`.
  - **EXTRA:** on the Replica only. `primary_state` is `None`, `replica_state` is the Item.
  - **CHANGED:** on both, but `fields` differ. Both states are set.
  - Equal Items produce nothing.
- Order the result by Setting (in enum order), then by Key.

**`mark_conflicts(drift)`**
- Takes `{replica_name: [Drift]}`.
- For each `(setting, key)` that has Drift on two or more Replicas: if their `replica_state` values are **not all equal**, every one of those Drift entries gets `conflict=True`. `None` counts as a state, so one Replica missing an Item while another has it changed is a Conflict.
- Replicas that agree with each other don't get marked.
- Return new lists, without mutating the input. `Drift` is frozen, so use `dataclasses.replace`.

**`fingerprint(drift)`**
- Returns `""` for an empty list.
- Otherwise returns the SHA-256 hex digest of a canonical JSON of the sorted `(setting, key, kind, primary_state, replica_state)` tuples, serialised with `items.item_to_json`.
- It must be the same regardless of the input order.

## Tests
- Identical snapshots → no Drift.
- One each of MISSING, EXTRA and CHANGED.
- A groups-only change is CHANGED.
- A comment-only change is CHANGED.
- **Conflicts:**
  - Two Replicas with the same extra Item → no Conflict.
  - Two Replicas with different `replica_state` for the same key → both are Conflicts.
  - One Replica missing an Item and another with it changed → Conflict.
  - A single Replica never has a Conflict.
- `fingerprint` is stable when the input is shuffled, and `""` when empty.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
