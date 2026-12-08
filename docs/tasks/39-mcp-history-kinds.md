# Task 39: Setting changes in MCP list_history

## Goal
History holds writes (Revert, Promote, Undo) and setting changes (Auto-revert on or off, Settings edits). The web History page shows both, but the MCP `list_history` tool read only writes, so agents never saw setting changes.

## Files
- `src/plumb/mcp_server.py` (`list_history`, with `_write` and `_change` helpers)
- `tests/unit/test_mcp.py`
- `CHANGELOG.md`, `docs/tasks/README.md`, this file

## Behaviour
1. `list_history` keeps its parameters (instance, action, limit) and reads `HistoryStore.timeline()`.
2. Each entry has `kind`: `write` for a History entry (fields unchanged), or `setting_change` with `id`, `at`, `actor`, `instance` (null when empty), `change`, `before` and `after`.
3. `action` also accepts `settings`, which returns setting changes only.
4. The response keeps its `entries` key only.

## Decisions
- Setting changes go in list_history with a kind field, not a separate tool (maintainer, 2026-12-08).

## Tests
- A Revert and a recorded setting change come back newest first, with the right `kind`.
- `action="settings"` returns only the setting change; `action="revert"` only the write.
- A setting change with no Instance comes back with `instance: None`.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
