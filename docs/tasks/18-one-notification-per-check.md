# Task 18: One Drift notification per Check

## Goal
One edit on the Primary shows up as Drift on every Replica, and today each Replica sends its own "Drift found" notification. With three Replicas, that's three pings for one change. Send one notification per Check that lists every Replica affected.

## Files
- `src/plumb/runner.py`: `check()` and `_record_state()` collect events instead of emitting each one
- `src/plumb/notify.py`: emit one grouped message per event type
- `tests/unit/test_notify.py`, `tests/unit/test_runner.py`

## Behaviour
- After a Check, group `drift_found` events into one notification, and `drift_cleared` events into another. The title names the count ("Plumb: Drift on 3 Replicas"). The body has one line per Replica, using the existing `drift_summary`.
- With one Replica affected, keep today's title and body exactly.
- With `public_url` set, a single Replica links to `/replicas/<name>` as today, and several Replicas link to `/`.
- `instance_unreachable`, `instance_recovered` and `gravity_failed` stay one per Instance.
- The per-event switches in `notifications.events` still apply.

## Tests
- three Replicas drifting in one Check give one `drift_found`
- one Replica gives today's message unchanged
- a mixed Check (one found, one cleared) gives one of each
- a switched-off event sends nothing

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.

## Not in this task
- Digests across several Checks
