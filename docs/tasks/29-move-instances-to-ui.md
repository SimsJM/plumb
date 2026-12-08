# Task 29: Move config.yml Instances to the UI

## Goal
An install whose Instances are in `config.yml` can't manage them in the UI: no Edit, no Auto-revert switch. Moving meant deleting the YAML blocks, restarting and typing every URL and password into Setup again, and Instances in both places stopped Plumb from starting. Make it one reviewed click.

## Files
- `src/plumb/setup.py`, `src/plumb/main.py`, `src/plumb/web/routes.py`
- `src/plumb/web/templates/_instances.html`, `src/plumb/web/templates/dashboard.html`
- `README.md`, `CHANGELOG.md`, `docs/adr/0002-instances-stored-in-database.md`, `docs/tasks/README.md`
- `tests/unit/test_setup.py`

## Behaviour
1. **Manage these in the UI.** On a `config.yml` install the Dashboard offers it under the Instance cards. A review names the Instances, says the passwords are copied and stored encrypted, and says to remove `primary:` and `replicas:` from `config.yml` afterwards. Confirming saves the current Instances to the database (`POST /instances/move`), then Checks. The UI manages them at once, with no restart.
2. **The database wins.** At startup, Instances in both places use the database's, with a log warning. Before, this was a `ConfigError`. `config.yml` is read-only, so Plumb can't remove them itself.
3. **Reminder.** While `config.yml` still lists Instances that are ignored, the Dashboard says so and says the Pi-hole password variables in `.env` can be deleted. Plumb never edits `.env`.
4. A second move answers 409.

## Decisions (maintainer, 2026-12-08)
- A button with a database-wins rule, not a hard stop at startup: forgetting to edit `config.yml` mustn't leave Plumb down after a reboot or deploy.
- Old `.env` password variables are left alone and mentioned, not warned about at every start.

## Tests
- stored Instances win over `config.yml` ones
- the move copies names and passwords, enables managing, shows the reminder, and refuses a second time
- a restart after the move uses the stored Instances while `config.yml` still lists the old ones

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
