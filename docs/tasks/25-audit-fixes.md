# Task 25: Fixes from the code audit

## Goal
Four findings from the November 2026 code audit. One commit per fix.

## Files
- `src/plumb/pihole.py`, `tests/unit/test_pihole.py`, `tests/integration/test_raw_dns.py`
- `src/plumb/notify.py`, `tests/unit/test_notify.py`
- `src/plumb/runner.py`, `src/plumb/web/routes.py`, `tests/unit/test_runner.py`, `docs/tasks/INTERFACES.md`
- `src/plumb/history.py`, `tests/unit/test_history.py`

## Behaviour
1. **Deleting a local DNS record or CNAME can fail.** Plumb normalises these records (case, spaces), but Pi-hole matches a DELETE on the exact stored text. `delete()` now reads the Replica's raw list and uses the stored text whose normalised key matches. A CNAME update (delete then create) goes through it too. An integration test seeds mixed-case records on a Replica and Reverts them. Pi-hole rejects leading, trailing and repeated spaces, so only case can differ.
2. **A notification send blocks the event loop.** Apprise's `notify()` now runs in the default executor. Pending futures are held, and a done-callback logs a failure. With no running loop the send runs inline.
3. **Two Instance edits at once can drop one.** `Runner.replace_instances(change, save)` takes a change function and applies it to the current Instances inside the lock. Setup passes `lambda _: instances`. The connection test stays outside the lock.
4. **History scans the table once per row.** A `history_item` index on `(instance, setting, item_key, id)` is added to `SCHEMA`, which runs on every start, so upgraded installs get it.

## Tests
- delete uses the stored text for a local DNS record and a CNAME update
- a slow send doesn't block the caller, a failing send is logged, no loop runs inline
- two concurrent adds both survive
- the index exists after opening an existing database
- integration: Revert of a mixed-case host record and CNAME on a real Pi-hole

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes, and CI is green.

## Not in this task
- Notification retries
