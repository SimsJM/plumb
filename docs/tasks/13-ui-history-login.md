# Task 13: UI, History and login pages

## Goal
The History page with filters, pagination and Undo, plus the login page.

## Files
- `src/drift_catcher/web/routes.py` (add routes)
- `src/drift_catcher/web/templates/`: `history.html`, `_history_rows.html`, `login.html`
- `src/drift_catcher/auth.py` (render `login.html` instead of any placeholder)
- `tests/unit/test_web_history.py`
- Read only: `history.py`, `runner.py`, `base.html`

## History page (`GET /history`)
- **Query parameters:** `instance`, `action`, `setting` and `page` (from 1, 50 rows per page). They're passed through to `HistoryStore.list` / `count`.
- **Filters:** a filter form of three `<select>`s (Instance names from config, actions, Settings), each with "All". It submits with GET.
- **Columns:** time (UTC), actor, action, Instance, Setting, Item key, a before → after summary, and the result (✓, or ✗ with the error).
- **Undo:**
  - An **Undo** button on each row where `ok` is true: `hx-post="/history/{id}/undo"`, with `hx-confirm="Undo this change on <instance>?"`.
  - The route calls `runner.undo(id, actor)` and returns that row's refreshed `_history_rows.html` fragment, plus a message line with the `ItemResult.message`.
  - A refused Undo (the guard) shows its message clearly, for example "changed since; review the current Drift instead".
- **Pagination:** Previous/Next links that keep the filters, and "Page X of Y".
- **Empty state:** "No changes recorded yet".

## Login page (`GET /login`)
- Only when `auth: builtin`. Otherwise redirect to `/`.
- A form with one password field (`<label for>`, `autocomplete="current-password"`) and a submit button.
- It shows "Wrong password" after a failed attempt.
- A logged-in user visiting `/login` is redirected to `/`.

## Tests (TestClient, a fake Runner, a real HistoryStore on `tmp_path` with seeded entries)
- History lists the newest first.
- Each filter narrows the results.
- Pagination shows the right rows and keeps the filters in its links.
- The Undo button appears only on `ok` rows.
- An Undo POST calls `runner.undo` and renders its message.
- An Undo without CSRF → 403.
- The login page renders under `auth: builtin` and redirects under `auth: none`.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
