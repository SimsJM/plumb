# Task 17: Empty-Primary guard

## Goal
Stop a reset or half-empty Primary from wiping the Replicas. Today, if the Primary loses its Items (for example after a reinstall), every Replica Item shows as **Extra** Drift. Ticking "All" and choosing Revert, or an agent with `mcp.allow_writes`, then deletes them all. This must exist before Auto-revert (task 20). pihole-sync has the same guard (`ALLOW_EMPTY`).

## Files
- `src/plumb/apply.py`: the guard check before any write
- `src/plumb/runner.py`: pass the guard result through `apply()`
- `src/plumb/web/routes.py`, `src/plumb/web/templates/drift.html`: the warning banner and the extra confirmation
- `src/plumb/mcp_server.py`: refuse guarded Reverts
- `tests/unit/test_apply.py`, `tests/unit/test_routes.py` (or wherever the Drift view is tested), `tests/unit/test_mcp*.py`
- Docs: `README.md` (Features or Troubleshooting), `docs/tasks/INTERFACES.md` if a signature changes

## Behaviour
- **The rule (stateless):** a Revert is *mass-delete* when, for any Shared setting, the selected Extra Items are more than half of that Replica's Items in that setting **and** at least 5 Items. The Default group never counts.
- **Drift view:** when a Replica's Drift for a Shared setting meets the rule even before anything is selected, show a notice above the table, using the `conflict` colour and the word as well. Say what it means: "The Primary has almost no <setting>. If it was reset, Promote instead, or fix the Primary first."
- **UI Revert:** a mass-delete Revert needs a second confirmation in the review box. The button text names the count: "Delete 212 blocklists from pihole-2". Without JavaScript, the server refuses unless the form carries `confirm_mass_delete=1`.
- **MCP:** `revert` refuses a mass-delete with a `ToolError` that explains the rule. There is no override over MCP.
- **Promote and Undo** are not guarded.
- Use the glossary words. The notice is shown as text, not colour alone.

## Tests
- the rule: just under and just over half; under 5 Items; Default group ignored; Changed and Missing Items don't count
- the UI refuses without `confirm_mass_delete`, and allows with it
- MCP refuses a mass-delete and allows a small Revert
- the banner shows only when the rule is met

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.

## Not in this task
- Auto-revert's use of the guard (task 20)
- Remembering Item counts between Checks
