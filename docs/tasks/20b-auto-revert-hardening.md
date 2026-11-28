# Task 20b: Harden Auto-revert

## Goal
Auto-revert (task 20) writes to people's DNS servers without a person reviewing it, so it must not delete what a reset Primary lost, must not forget what a person Undid, and must say clearly why it stopped. This task closes four gaps found after task 20 merged.

## Depends on
Task 20.

## Files
- `src/plumb/history.py`: a new `auto_revert_state` table (created on startup like the others) with `load_auto_revert` and `save_auto_revert`
- `src/plumb/runner.py`: load and save the Auto-revert state, the Primary drop hold, the restart wait, write failures, gravity stamps
- `src/plumb/pihole.py`: make `ftl_uptime()` and `gravity_updated()` public
- `src/plumb/web/routes.py`: Setup saves its Instances through `Runner.replace_instances`
- `tests/fakes.py`: `ftl_uptime`, `gravity_updated`, a gravity stamp tests can bump, a configurable write error
- `tests/unit/test_runner.py`, `tests/unit/test_history.py`
- Docs: `README.md` (Features, Troubleshooting), `docs/SPEC.md` §7.1, `docs/tasks/INTERFACES.md`, `docs/ROADMAP.md`

## Behaviour

### 1. Undo holds and loop counts survive a restart
Every merge to main redeploys and restarts Plumb, so this bites often.
- The per-Replica Auto-revert state (the tries per Drift, including Undo holds, and the mass-deletes already notified) is kept in SQLite. Load it when the Runner starts and save it when it changes.
- A Replica's rows are cleared when that Instance is removed, renamed or made Primary.

### 2. The guard catches small or partial Primary wipes
The stateless rule (task 17: at least 5 Items and over half) stays as it is for manual Reverts. Auto-revert adds two checks:
- **Primary drop hold.** Keep the Primary's Item counts per Shared setting from the last good Check. In a Shared setting, Auto-revert holds Extra deletions (it doesn't delete them) when the Primary's count fell to 0 from 1 or more, or fell by more than half since that baseline. Creates and updates still go ahead. Notify once per hold: "The Primary's <setting> dropped from N to M since the last Check. Auto-revert won't delete <setting> on Replicas until you Revert them yourself or the Primary recovers."
- **The baseline doesn't follow the drop.** While a hold is active for a setting, keep the old baseline, or the next Check would see no drop and delete everything. The hold clears when the Primary's count recovers to more than half of the baseline, or when a person Reverts (UI, revert-all or MCP) in that setting on any Replica. That Revert is the person accepting the new state, so the baseline resets to the current count. On the very first Check, with no baseline, only the stateless guard applies.
- **Primary just restarted.** If the Primary's FTL uptime is under 120 seconds, skip Auto-revert for this Check entirely, with no notification; the next Check retries. Read the uptime only when there is something to Auto-revert.

### 3. Failed writes aren't blamed on another writer
- A failed Auto-revert write (`ItemResult.ok` false) doesn't count towards `AUTO_TRIES`. After 2 failed writes for the same Drift, stop retrying it and notify once, quoting the error: "Auto-revert couldn't write <item> to <replica>: <message>". For a permissions or auth failure, add the pointer to the Troubleshooting entry about `app_sudo`.
- Only Drift that comes back after a successful write gets the loop note. Either count starts over when the Drift changes.

### 4. Pi-hole's own scheduled gravity doesn't count as a loop
Pi-hole rebuilds gravity on its own schedule (weekly). A write made during that rebuild gets a 2xx and is then lost when gravity swaps its database in.
- Record the Replica's gravity stamp (`gravity.last_update`) once Plumb's own writes have settled: right after the Auto-revert writes if Plumb started no gravity there, or once the gravity Plumb started has loaded.
- If Drift comes back and the stamp has changed since, a gravity Plumb didn't start ran in between. That return isn't a try: retry, and record the new stamp. A stamp that Plumb's own gravity changed never grants a free retry, or a blocklist fight would rebuild gravity every Check forever.

## Tests
- after a restart (a new Runner on the same database), an Undo-held Item still isn't Auto-reverted; a loop at its limit stays stopped and isn't notified again; removing a Replica clears its rows
- Primary wiped from 3 local DNS records to 0: nothing deleted, one notification, still held on the next Check and after a restart
- a Primary that loses over half of 20 blocklists is held; one that loses 1 of 20 is Auto-reverted
- the hold clears when the Primary recovers, and when a person Reverts
- a Primary with uptime under 120 seconds means no writes
- the first Check with no baseline uses only the stateless guard
- a write that keeps failing with a permissions error gives "couldn't write" with the `app_sudo` pointer, never the loop note, and stops after 2; a write that succeeds and comes back still gives the loop note
- Drift back after an external gravity is retried without using a try; with no stamp change it counts as before; a blocklist loop with Plumb's own gravity still stops after `AUTO_TRIES`
- Auto-revert while a Plumb-started gravity runs on that Replica waits for it, and the follow-up Check reports the right status

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.

## Not in this task
- A hold for manual Reverts (they keep the stateless rule and its confirmation)
- Detecting an Instance whose URL was edited to point at a different Pi-hole
