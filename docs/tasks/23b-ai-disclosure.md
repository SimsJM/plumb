# Task 23b: Say plainly that Plumb is AI-generated

## Goal
Plumb was mostly written by AI coding agents, working from a human-written spec, glossary and task files. On `main` at the time of writing, 23 of 24 non-merge commits carry a `Co-Authored-By: Claude` trailer. People deciding whether to run Plumb against their DNS deserve to know that up front. Say it in the README, in the contributor docs and in the release notes, accurately and without excuses.

## Depends on
Task 23 (it creates `CONTRIBUTING.md` and `CHANGELOG.md`).

## Files
- `README.md`: a short "How Plumb is built" section, linked from Contents, plus one line near the top
- `CONTRIBUTING.md`: the AI-assisted contributions policy
- `CHANGELOG.md`: one line in the 0.1.0 entry
- `docs/tasks/README.md`: say these files are the prompts the agents were given

## Behaviour
- **Measure first, then write.** Count AI-co-authored commits with `git log --no-merges --format=%B | grep -ci "Co-Authored-By: Claude"` against `git log --no-merges --oneline | wc -l`, and state the real figure with the date. Don't round it into something vaguer ("partly", "assisted").
- **Ask the maintainer** what human review actually happened before writing it down: who wrote the spec, ADRs and glossary, whether every PR was read, and what was tested on real Pi-holes. Write only what they confirm. Never claim "every line was reviewed by a human" unless they say so.
- **README section (about five sentences).** Cover:
  - The code, tests and most docs were written by AI coding agents (name them, for example Claude Code).
  - What the person did: the spec, design decisions and review, as confirmed above.
  - How it was checked: the unit tests, the integration tests against real Pi-hole containers in CI, and running it on the maintainer's own Pi-holes.
  - What that means for users: review the code like any small project, and keep backups. Plumb's History and Undo exist for this reason, but they aren't a substitute.
- **Near the top of the README,** in the intro or the badges, add one plain line, for example: "Built with AI coding agents; see How Plumb is built."
- **CONTRIBUTING:**
  - AI-assisted pull requests are welcome.
  - Say so in the PR description.
  - The contributor is responsible for having run the tests and for understanding the change.
  - Keep the `Co-Authored-By` trailers.
- **Tone.** Use the voice in `docs/design-system/README.md`. State facts, not apologies or marketing. Don't call it "AI-powered": Plumb itself uses no AI at runtime. Say so, because people will ask. The MCP server only lets an agent you choose talk to it.

## Done when
- The figures in the README match the `git log` counts on the day you write it.
- The maintainer has confirmed the review wording.
- `uv run ruff check . && uv run pytest tests/unit` still passes.

## Not in this task
- Rewriting commit history or trailers
- A badge from a third-party service
