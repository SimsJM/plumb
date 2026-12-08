# Task 38: Settings page

## Goal
Changing how often Plumb Checks, or where it sends notifications, meant editing `config.yml` and restarting, with no record of the change. Make the everyday settings editable in the UI, recorded in History.

## Files
- `src/plumb/settings.py` (new), `history.py`, `notify.py`, `updates.py`, `main.py`, `web/routes.py`
- templates `settings.html` (new), `base.html`, `history.html`
- `README.md`, `CHANGELOG.md`, `docs/ROADMAP.md`, `docs/adr/0002-instances-stored-in-database.md`, `docs/tasks/INTERFACES.md`, `docs/tasks/README.md`
- `tests/unit/test_settings.py` (new)

## Behaviour
1. **Scope.** `check_interval_seconds` (at least 30), notification URLs and events, `public_url`, `check_for_updates`. Auth, bind, database, MCP and every secret stay in `config.yml`/`.env`, because a web page could lock you out with them.
2. **Storage.** One row in a `settings` table. Notification URLs are encrypted with the key derived from `PLUMB_SECRET_KEY`. They're never shown back: the page says how many are saved, blank keeps them, and entering URLs replaces all of them. "Remove all" clears them. URLs that can't be decrypted after a key change are dropped with a warning.
3. **Precedence, as in task 29.** If `config.yml` sets any of these keys and nothing is stored, the page is read-only and offers **Manage these here**, which copies the current values. Once stored, the database wins at startup, with a log warning and a page notice naming the `config.yml` keys to remove.
4. **Live.** Saving applies at once: the Check loop reads the interval each pass, the notifier is reconfigured (`Notifier.reconfigure`), and the update watcher reads `check_for_updates` on each pass, fetching nothing while it's off.
5. **History.** Each changed setting is a Setting change row with before → after, for example `Check interval 300 s → 120 s` or `Notification URLs 1 set → 2 set`, never the URLs themselves. `setting_changes` gains `before` and `after` and loses its CHECK. Existing databases get a one-time rebuild that keeps their rows.

## Decisions (maintainer, 2026-12-08)
- Scope: Check interval, notifications, public URL and update notice. Not MCP writes.
- The database wins, after a Manage these here copy, as for Instances.
- Recorded in History with before → after.

## Tests
- `changes()` wording and URL hiding; URLs encrypted at rest and dropped after a key change
- the old `setting_changes` table is widened, keeping rows, and only once
- saving applies now, reconfigures the notifier, records History; blank keeps URLs; remove clears them
- a bad interval or URL is refused
- `config.yml` settings: read-only, 409 on save, move, then the database wins after a restart
- the update watcher reads the switch on each pass

## Not in this task
- A "send a test notification" button
- MCP settings

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
