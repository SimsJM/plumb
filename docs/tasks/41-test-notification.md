# Task 41: Send a test notification

## Goal
After saving notification URLs on the Settings page, nothing checks they work until a real event happens. A **Send a test notification** button sends to the saved URLs and says whether Apprise delivered it.

## Files
- `src/plumb/notify.py` (`Notifier.send_test`)
- `src/plumb/web/routes.py` (`POST /settings/test`)
- `src/plumb/web/templates/settings.html`
- `CHANGELOG.md`, `docs/tasks/README.md`, `docs/tasks/INTERFACES.md`
- `tests/unit/test_notify.py`, `tests/unit/test_settings.py`

## Behaviour
1. `Notifier.send_test() -> tuple[bool, str]` is synchronous, so it can report the result. With no URLs saved it returns "No notification URLs are saved." It sends the title "Plumb: test notification" and a body, with the Public URL's `/settings` link when set. It ignores the event switches. Errors name the exception type only, never the URL.
2. `POST /settings/test` runs it in a thread, flashes the result to `/settings` and redirects. It is not recorded in History.
3. The button sits in the Notifications box and is hidden while settings come from `config.yml`. The result shows as a notice at the top of the page.

## Decisions (maintainer, 2026-12-08)
- Test the saved URLs only; not recorded in History (maintainer, 2026-12-08).


## Tests
- `send_test` with no URLs, with an injected send, and with an injected send that raises (the URL never appears in the message)
- the button posts to `/settings/test`, the page shows "Sent.", and the test title arrives
- the button is absent while settings come from `config.yml`

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
