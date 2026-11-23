# Task 10: Runner and app wiring

## Goal
Tie the modules together: scheduled Checks, Apply and Undo under one lock, gravity runs in the background, persisted state and notifications. Then start the FastAPI app with the Runner. See INTERFACES.md → runner.py and main.py.

## Files
- `src/drift_catcher/runner.py`
- `src/drift_catcher/main.py`
- `tests/unit/test_runner.py`
- Read only: every other module in `src/drift_catcher/`, plus `tests/fakes.py`

## Runner
- **Lock:** one `asyncio.Lock`. `check`, `apply` and `undo` each take it for their whole run.
- **`check()`:**
  1. Snapshot the Primary. On `InstanceUnreachable`:
     - Set the Primary's status to `unreachable`, and set every Replica to `stale` while keeping its previous Drift from `latest`.
     - Persist the Primary's state and emit its events.
     - Store and return the result with `primary_reachable=False`.
  2. Snapshot each Replica (sequentially is fine). If one is unreachable, mark it `unreachable` with empty Drift. Otherwise run `diff.compare`.
  3. Run `diff.mark_conflicts` over all the Replicas' Drift.
  4. **Statuses:**
     - The Primary is `ok`.
     - A Replica is `drift` if it has any Drift, else `ok`.
     - Any Instance in `self.rebuilding` shows `rebuilding` instead of `ok` or `drift`.
  5. For each Instance:
     - Build `InstanceState` (the fingerprint via `diff.fingerprint`, for Replicas only).
     - Call `notify.transitions(history.get_state(name), new)`, and emit each event with `drift_summary` or `"<name> unreachable"` / `"<name> recovered"` as the body.
     - `set_state` with the new state. For a `stale` status, skip persistence and events.
  6. Store the result in `self.latest` and return it.
- **`apply(action, replica, selected, actor)`:**
  - Build `seen` from `self.latest.drift[replica]`.
  - Call `apply_action`.
  - For each Instance in `gravity_needed`, start a background gravity task (below).
  - Release the lock, then run `check()` once more so the UI shows the new state.
  - Return the results.
- **`undo(entry_id, actor)`:** the same as `apply`, but calling `undo_entry`.
- **Background gravity task:**
  - Add the Instance to `self.rebuilding`, then open a client and call `run_gravity()`.
  - On failure, `notifier.emit("gravity_failed", name, str(err))`.
  - Always remove it from `self.rebuilding` at the end.
  - Keep a reference to the task so it isn't garbage-collected.
- **`run_forever()`:** `check()` immediately, then every `cfg.check_interval_seconds`. An unexpected exception in one Check is logged and the loop keeps going.

## main.py
- **`create_app(cfg=None, runner=None)`:**
  - Loads config if none is given.
  - Logs each `startup_warnings` line at WARNING.
  - Builds `HistoryStore`, `Notifier` and `Runner`.
  - Uses a FastAPI `lifespan` that starts `run_forever()` as a task and cancels it on shutdown.
  - Stores `cfg`, `history` and `runner` on `app.state`.
- For now, add `GET /healthz` → `{"status": "ok"}`. Routes and auth come in tasks 11 and 12.
- **`run()`:** `uvicorn.run(create_app(), host=cfg.bind, port=cfg.port)`.

## Tests (FakePihole factory, `tmp_path` database, a fake Notifier `send`)
- **A Check with Drift on one Replica:**
  - The statuses are right.
  - `drift_found` is emitted once.
  - A second identical Check emits nothing.
- A Replica that's unreachable, then recovers → exactly one `instance_unreachable`, then one `instance_recovered`.
- Primary unreachable → the Replicas are `stale` and keep their previous Drift.
- An apply that reverts all the Drift → the follow-up Check emits `drift_cleared`.
- A blocklist Revert → gravity runs on that Replica, and a gravity failure emits `gravity_failed`.
- Concurrent `check()` calls don't overlap (check the fake's call log).
- `create_app` with an injected `runner` serves `/healthz` (use `fastapi.testclient.TestClient`).

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
