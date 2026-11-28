# Build tasks for coding agents

`docs/SPEC.md` is the full design. These task files split it into small pieces, each one small enough to fit a short context window. **If a task file and SPEC.md disagree, SPEC.md wins.** Report the conflict instead of guessing.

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

## Rules for every task

- Python 3.12+, using `uv run` for every command.
- Use no dependencies beyond those listed in task 01.
- Never use Pi-hole's Teleporter endpoints.
- Never log or display passwords, session IDs or the secret key.
- Every new function with logic gets a unit test in `tests/unit/`.
- `uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` must pass before you commit.
