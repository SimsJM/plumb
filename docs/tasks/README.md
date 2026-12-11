# Build tasks for coding agents

`docs/SPEC.md` is the full design. These task files split it into small pieces, each one small enough to fit a short context window. **If a task file and SPEC.md disagree, SPEC.md wins.** Report the conflict instead of guessing.

`AGENTS.md`, `CLAUDE.md` and this `docs/tasks/` folder are the build plan Plumb was made with, using coding agents. These task files are the prompts the agents were given. You don't need them to use or contribute to Plumb.

## How to run a task

One task per agent session, in numeric order. Each session reads **only** these files:

1. `GLOSSARY.md`: domain words. Use them exactly in names, UI text and messages.
2. `docs/tasks/INTERFACES.md`: the shared types and function signatures. Never change a signature without updating that file in the same commit.
3. The one task file.
4. Only the existing source files that the task's "Files" section lists.

## Prompt template

> Read GLOSSARY.md, docs/tasks/INTERFACES.md and docs/tasks/NN-name.md. Implement only that task. Touch only the files it lists. When finished, run the commands under "Done when", fix anything that fails, then commit with the message `task NN: <title>`. Do not start the next task.

## Order

| # | Task | Depends on |
|---|---|---|
| 01 | Project scaffold | none |
| 02 | Config loading | 01 |
| 03 | Items and identity | 01 |
| 04 | Pi-hole client | 02, 03 |
| 05 | Check (Drift and Conflicts) | 03 |
| 06 | History store | 03 |
| 07 | Revert and Promote | 04, 05, 06 |
| 08 | Undo | 07 |
| 09 | Notifications | 02, 05 |
| 10 | Runner and app wiring | 07, 08, 09 |
| 11 | Auth and security | 10 |
| 12 | UI: Dashboard and Drift view | 11 |
| 13 | UI: History and login pages | 12 |
| 14 | Docker and README | 13 |
| 15 | Integration tests and CI | 14 |
| 16 | Setup in the UI | 15 |

### After v0.1

These come from `docs/ROADMAP.md` and the product review of November 2026, not from SPEC.md. For these, ROADMAP.md and the task file are the source of truth.

| # | Task | Depends on |
|---|---|---|
| 17 | Empty-Primary guard | none |
| 18 | One Drift notification per Check | none |
| 19 | Revert on every Replica | 17 |
| 20 | Auto-revert | 17 (18 recommended) |
| 20b | Harden Auto-revert | 20 |
| 21 | Manage Instances after Setup | none |
| 22 | Screenshots in the README | none |
| 23 | Tidy the repo for open-source release | none |
| 23b | Say plainly that Plumb is AI-generated | 23 |
| 24 | First release, v0.1.0 | 23, 23b (17 and 22 recommended) |
| 25 | Fixes from the code audit | none |
| 26 | Fixes from the second audit pass | none |
| 28 | Harden the homelab deploy | 26 |
| 29 | Move config.yml Instances to the UI | none |
| 30 | Auto-revert switch | 29 |
| 31 | Login failed, not Unreachable | none |
| 32 | Say when app_sudo is off | none |
| 33 | Select all Drift | none |
| 34 | History filters | none |
| 35 | Say that CNAME writes restart DNS | none |
| 36 | A link per Replica in notifications | none |
| 43 | Blocklist health for agents | none |
| 37 | Say when results were lost to a restart | none |
| 44 | A read-only MCP token | none |
| 38 | Settings page | 29, 30 |
| 39 | Setting changes in MCP list_history | 38 |
| 41 | Send a test notification | 38 |
| 40 | Record Instance changes in History | 38 |
| 42 | History retention | 38 |
| 45 | Tidy the copy and fix the Settings layout (to do) | none |
| 46 | Layout and colour fixes from the UI review (to do) | none |

## Rules for every task

- Python 3.12+, using `uv run` for every command.
- Use no dependencies beyond those listed in task 01.
- Never use Pi-hole's Teleporter endpoints.
- Never log or display passwords, session IDs or the secret key.
- Every new function with logic gets a unit test in `tests/unit/`.
- `uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` must pass before you commit.
