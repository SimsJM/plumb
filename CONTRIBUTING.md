# Contributing to Plumb

Thanks for helping. Bug reports, fixes and docs are all welcome. For a big change, open an issue first so we can agree on it before you build it.

## Set up

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/SimsJM/plumb.git && cd plumb
uv sync
```

## Test

Run these before you open a pull request. All three must pass:

```bash
uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit
```

The integration tests start two real Pi-hole v6 containers, so they need Docker. They're skipped unless you opt in:

```bash
PLUMB_INTEGRATION=1 uv run pytest tests/integration -m integration -v
```

CI runs them on every pull request. Every new function with logic gets a unit test in `tests/unit/`.

## Rules

- **Use the glossary's words.** Names, UI text and messages use the terms in [`GLOSSARY.md`](GLOSSARY.md) (Instance, Primary, Replica, Check, Drift, Conflict, Revert, Promote, History, Undo) and avoid the words it lists under _Avoid_.
- **Follow the design system.** UI work takes its colours, type, spacing and voice from [`docs/design-system/README.md`](docs/design-system/README.md) and `tokens.json`. After editing `tokens.json`, run `uv run python scripts/build_tokens_css.py`.
- **Never use Pi-hole's Teleporter endpoints.** Plumb writes Items one at a time through the REST API, because a Teleporter import can restart Pi-hole's DNS service. See [ADR 0001](docs/adr/0001-item-level-api-apply.md).
- **Never log or display** passwords, session IDs or the secret key.
- **No new dependencies** without agreeing it in an issue first.

## AI-assisted contributions

Plumb is built with AI coding agents, so AI-assisted pull requests are welcome. Say so in the pull request description. You're responsible for having run the tests and for understanding the change. Keep the `Co-Authored-By` trailers in your commits.

## Pull requests

Keep each pull request to one change, and say what it does and why. The template asks for the checks above. If you change what users see, add a line under "Unreleased" in [`CHANGELOG.md`](CHANGELOG.md).

`AGENTS.md`, `CLAUDE.md` and `docs/tasks/` are the build plan used with coding agents. You can ignore them.

To report a security problem, don't open an issue. See [SECURITY.md](SECURITY.md).
