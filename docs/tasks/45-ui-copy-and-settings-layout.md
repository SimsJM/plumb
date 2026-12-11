# Task 45: Tidy the copy and fix the Settings layout

## Goal
The UI review on 2026-12-08 found the helper text long and wordy: it explains how things work when the reader needs what to do. The Settings page layout is also broken. Not started; decisions are still to be made with the maintainer.

## Files
- templates `_auto_revert.html`, `_instances.html`, `drift.html`, `settings.html`, `history.html`, `_undo.html`, `revert_all.html`
- `src/plumb/web/routes.py` (`CNAME_NOTE`), `src/plumb/web/static/style.css`
- `tests/unit/` assertions on the changed wording

## Behaviour
1. **Copy rule.** The label says what it is, the hint is at most one short clause, and the reasons go in the README. Suggested rewrites (the maintainer may replace them):

| Where | Now | Shorter |
|---|---|---|
| Replica page, Auto-revert | "Off After each Check, Plumb Reverts this Replica's Drift without review. Conflicts, and Drift that keeps coming back, wait for you." | "Auto-revert: Off · Fixes Drift after each Check. Conflicts wait for you." |
| Replica page, from config.yml | "Set in config.yml. To switch it here, choose Manage these in the UI on the Dashboard." | "Set in config.yml." |
| Primary card, app_sudo | the six-line notice | "Can't write Local DNS or CNAMEs (app_sudo off)" + a "Why?" link to the README |
| Settings, URLs | "0 saved. They hold tokens, so they're never shown here. To replace them, enter every URL, one per line. Leave blank to keep them." | "0 saved (hidden). Enter URLs to replace them." |
| Settings, retention | "Leave blank to keep everything. Older rows are deleted once a day, and can't be undone." | "Blank keeps everything." |
| Settings, intro | "Changes apply straight away and are recorded in History. Secrets, the login, …" | "Changes apply at once and show in History." |
| Replica page, under the buttons | "Revert makes … Promote writes …" | remove: the button labels already say it |
| CNAME note | "…for about 2 seconds each time. Clients retry, so most won't notice." | "CNAME writes restart DNS on <name> for ~2 s." |

2. **Settings layout.** Give the Settings fieldsets the stacked label, input and hint layout that `.setup-instance` has. Make the Apprise URL box a sensible size, and the public URL field full width.
3. **Notification events** go one per line in plain words ("Drift found", "Login failed", …), not the `drift_found`-style names.
4. **Save buttons:** make it clear that the History box saves separately from the rest of the page.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes, and fresh screenshots of every page at desktop, dark and phone show the fixes.
