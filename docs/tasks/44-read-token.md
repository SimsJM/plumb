# Task 44: A read-only MCP token

## Goal
`PLUMB_MCP_TOKEN` reaches the write tools whenever `mcp.allow_writes` is on, so a reporting agent had to hold a token that can change DNS. Add a token that can only read.

## Files
- `src/plumb/config.py`, `src/plumb/main.py`, `src/plumb/mcp_server.py`
- `README.md`, `.env.example`, `CHANGELOG.md`, `docs/tasks/INTERFACES.md`, `docs/tasks/README.md`
- `tests/unit/test_mcp.py`

## Behaviour
1. `PLUMB_MCP_READ_TOKEN`: at least 24 characters, and different from `PLUMB_MCP_TOKEN`, or startup stops with a `ConfigError`.
2. It reaches its own MCP server, built with `build_mcp(..., writes=False)`, so `revert`, `promote` and `undo` never exist for it, whatever `mcp.allow_writes` says.
3. `PLUMB_MCP_TOKEN` is unchanged. Either token alone turns `/mcp` on.
4. `BearerGuard` compares the header against every token (constant time) and routes to the matching server. Anything else gets 401.

## Decisions (maintainer, 2026-12-08)
- Add a read token. Don't replace the existing one, so the Warden's `.env` doesn't change.

## Tests
- the read token sees no write tools while the write token does
- a read token alone turns `/mcp` on; no token gets 401
- short and duplicate read tokens are refused

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
