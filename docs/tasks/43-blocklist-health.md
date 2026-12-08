# Task 43: Blocklist health for agents

## Goal
Pi-hole's `GET /api/lists` says, for each blocklist, whether its last download worked, how many domains it holds and when it last updated. Plumb drops these. The Warden (an agent, over MCP) needs them to spot failing or stale blocklists.

## Files
- `src/plumb/pihole.py` (`PiholeClient.blocklist_health`, `BLOCKLIST_STATUS`)
- `src/plumb/mcp_server.py` (the `blocklist_health` tool)
- `tests/fakes.py`, `tests/unit/test_pihole.py`, `tests/unit/test_mcp.py`
- `docs/API-NOTES.md`, `docs/tasks/INTERFACES.md`, `CHANGELOG.md`, `docs/tasks/README.md`

## Behaviour
1. `PiholeClient.blocklist_health()` returns, per list: `address`, `type`, `enabled`, `status` (updated, unchanged, failed using the cached copy, failed with no copy, or unknown), `domains` (the list's domain count, None when missing) and `updated` (ISO-8601 UTC, None when missing or 0).
2. The MCP tool `blocklist_health(instance=None)` reads every Instance, or the one named. An Instance that can't be reached or rejects its password gets `{"error": ...}` and the others still return. An unknown name is a tool error.
3. Read-only. It never writes to a Pi-hole.

## Decisions (maintainer, 2026-12-08)
- MCP tool only, no UI (maintainer, 2026-12-08)

## Tests
- `test_pihole.py`: the status mapping, dates and missing fields
- `test_mcp.py`: all Instances, one named Instance, an unknown name, and an unreachable Instance beside working ones

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
