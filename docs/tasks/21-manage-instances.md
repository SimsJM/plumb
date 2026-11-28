# Task 21: Manage Instances after Setup

## Goal
The ROADMAP v0.2 item. Today Setup is offered only while there's no Primary. To add a third Pi-hole, change a password or remove a Replica, you have to edit `config.yml` or change `PLUMB_SECRET_KEY` to force Setup again. Add an Instances page that reuses Setup's form and connection test. Decisions: ADR-0002.

## Files
- `src/plumb/web/routes.py`: `GET /instances`, `POST /instances` (reuse the Setup handlers where possible)
- `src/plumb/setup.py`: save changes to the stored Instances
- `src/plumb/web/templates/`: reuse `_setup_section.html`, and add a link in `base.html`'s menu
- `tests/unit/test_setup.py`, route tests
- Docs: `README.md` (Quick start, Configuration), `docs/ROADMAP.md`

## Behaviour
- **Only for Instances from Setup.** When the Instances come from `config.yml`, the page is read-only and says to edit the file.
- **Pre-filled form.** The form is filled with the stored names, URLs and TLS options. Passwords show as "unchanged" and are never sent to the browser. A blank password field keeps the stored one.
- **Adding or editing** an Instance needs a passing Test connection, as in Setup.
- **Removing a Replica** keeps its History rows, which show the name as it was. You can't remove the Primary here. Changing which Instance is the Primary is out of scope.
- **Saving** works like Finish in Setup: test again, save in one transaction, update `cfg` in place, run a Check.

## Tests
- add a Replica, edit a URL with the password unchanged, remove a Replica
- a failed test saves nothing
- `config.yml` Instances give a read-only page
- passwords never appear in the HTML

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.

## Not in this task
- Swapping the Primary
- Uploading a `ca_cert`
