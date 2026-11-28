# Task 23: Tidy the repo for open-source release

## Goal
The repo is public, but it still reads as one person's homelab project. Make it ready for strangers to use, report bugs and contribute, without removing anything Plumb needs.

## Files
- `.github/workflows/ci.yml`: the deploy job
- `README.md`, `AGENTS.md`, `docs/ROADMAP.md`, `pyproject.toml`
- New: `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, `.github/ISSUE_TEMPLATE/bug.yml`, `.github/ISSUE_TEMPLATE/config.yml`, `.github/pull_request_template.md`
- `docs/tasks/README.md`

## Checklist
1. **Personal infrastructure.** `ci.yml` names a homelab runner and containers ("CT 302 on Wotan", "CT 253"). Replace those with a neutral comment. Make sure the deploy job is skipped on forks: add `github.repository == 'SimsJM/plumb'` to its `if`. Keep the job itself.
2. **Secrets and personal details in history.** Scan the full git history, for example `git log -p --all | grep -n -i -E "password|secret|token|api[_-]?key|BEGIN .*PRIVATE"`, plus real-looking IPs, emails and hostnames. Report anything found to the maintainer. **Don't rewrite history** yourself.
3. **`pyproject.toml`.** Add the metadata: description, licence, `authors` (name only, no email unless the maintainer gives one), `urls` (homepage, issues, changelog), classifiers and keywords.
4. **`CONTRIBUTING.md`.** Cover:
   - setup with `uv`
   - the test commands from `docs/tasks/README.md`
   - the glossary rule (use `GLOSSARY.md`'s words)
   - design-system rules (point to `docs/design-system/README.md`)
   - "Never use Pi-hole's Teleporter endpoints"
   - how the integration tests run
5. **`SECURITY.md`.** Report security issues privately through GitHub's private vulnerability reporting, not in public issues. List what's in scope: Pi-hole passwords, the secret key, MCP writes, auth. Say which versions are supported.
6. **`CHANGELOG.md`.** Use the Keep a Changelog format. Write a `0.1.0` entry built from the merged PRs (`gh pr list --state merged`).
7. **Issue templates.** The bug form asks for:
   - Plumb version
   - Pi-hole version
   - how it's installed
   - whether the Instances came from Setup or `config.yml`
   - logs, with a reminder to remove passwords and URLs
8. **Agent-only files.** `AGENTS.md`, `CLAUDE.md` and `docs/tasks/` are fine to keep. Add one line to `docs/tasks/README.md` explaining they're the build plan used with coding agents. Also check `AGENTS.md`'s link to a claude.ai design-system page is fine to publish; if unsure, ask the maintainer.
9. **README.** Check every command in Quick start on a clean checkout. Add a "Contributing" and a "Security" line to Contents. The CI badge and the image name must match the real repo.
10. **Repo settings (tell the maintainer, don't change them):**
    - description and topics (`pihole`, `pi-hole`, `dns`, `homelab`, `self-hosted`)
    - private vulnerability reporting on
    - "Require approval for all external contributors" on fork workflows (the README already asks for this)

## Done when
- `uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.
- A fresh clone follows Quick start to a working login.
- The history scan is reported.

## Not in this task
- Tagging the release (task 24)
- Rewriting git history
