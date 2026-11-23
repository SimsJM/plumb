# Task 12: UI, Dashboard and Drift view

## Goal
Server-rendered pages using Jinja2 and htmx: the Dashboard, and a Drift view for each Replica with Revert and Promote.

## Files
- `src/drift_catcher/web/routes.py` (an `APIRouter`, included by `main.py`)
- `src/drift_catcher/web/templates/`: `base.html`, `dashboard.html`, `drift.html`, `_results.html`
- `src/drift_catcher/web/static/`: `htmx.min.js` (download htmx **2.0.x** and commit the file; **no CDN**), `style.css`
- `src/drift_catcher/main.py`: mount `/static`, include the router
- `tests/unit/test_web.py`
- Read only: `runner.py`, `diff.py`, `auth.py`

## Pages

**`base.html`**
- `<body hx-headers='{"X-CSRF-Token": "{{ csrf_token }}"}'>`
- A nav with Dashboard, History and Logout (Logout only when `auth: builtin`).
- Loads `style.css` and `htmx.min.js` from `/static`.

**`GET /` (Dashboard)**
- A card for each Instance showing its name, role (Primary/Replica), status as text plus a colour class, Drift count and last Check time (UTC, or "never").
- Replica cards link to `/replicas/{name}`.
- **"Check now"** button: `hx-post="/check"`. The route runs `runner.check()` and returns the refreshed card grid (an htmx swap of `#instances`).
- When `runner.latest` is `None`, show "No Check has run yet".

**`GET /replicas/{name}` (Drift view)**
- Returns 404 for an unknown or Primary name.
- One `<fieldset>` per Setting that has Drift, with a `<legend>` naming the Setting and its count.
- **Each Drift row has:**
  - a checkbox `name="item" value="<setting>|<json key>"` with a real `<label>`
  - the key rendered readably, and the kind (missing / extra / changed)
  - Primary vs Replica values side by side, with changed fields wrapped in `<mark>`
  - for a Conflict row, the label **"Conflict: revert only"**, and its Promote is disabled
- A "select all" checkbox per fieldset (a few lines of inline JS are fine).
- **Buttons:** `Revert selected` (`hx-post="/replicas/{name}/revert"`) and `Promote selected` (`hx-post=".../promote"`). Both use `hx-include` on the form and `hx-confirm`.
- Promote is disabled when any selected row is a Conflict. The server enforces this anyway; see task 07.
- No Drift → show "In sync with the Primary".

**`POST /replicas/{name}/revert` and `/promote`**
- Parse the `item` values into a `Selection`, then call `runner.apply(action, name, selection, actor)`.
- Return `_results.html`: a list showing each Item, ✓ or ✗, and its message. Below it, the refreshed Drift list.
- An empty selection → 400 with "Nothing selected".

**`POST /check`:** described under the Dashboard.

## Style
- Plain CSS, readable on a phone: one column under 640px, no horizontal scroll.
- Status colours (ok, drift, unreachable, stale, rebuilding) are always shown alongside the status word.
- Visible focus outlines.

## Tests (TestClient, `auth: none`, a fake Runner with a preset `latest`)
- The Dashboard lists every Instance with its status text.
- The Drift view groups rows by Setting, marks Conflicts and disables their Promote.
- An unknown Replica → 404.
- A Revert POST calls `runner.apply` with the parsed Selection and renders the results.
- An empty selection → 400.
- Every POST without a CSRF token → 403.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass. Also, manually: `uv run drift-catcher` with a real config shows the Dashboard.
