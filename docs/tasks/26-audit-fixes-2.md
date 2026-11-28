# Task 26: Fixes from the second audit pass

## Goal
Three findings from a second code audit, each checked against the code before fixing.

## Files
- `src/plumb/config.py`, `src/plumb/setup.py`, `src/plumb/web/routes.py`, `src/plumb/main.py`
- `.github/workflows/release.yml`
- `README.md`, `config.example.yml`, `docs/SPEC.md`, `docs/tasks/INTERFACES.md`, `CHANGELOG.md`
- `tests/unit/test_config.py`, `tests/unit/test_setup.py`

## Behaviour
1. **Instance names that break their own links.** A name goes into hrefs, notification links and History query strings, so `/ ? # & %` break them. `InstanceConfig` refuses them, which covers config.yml, the Setup form, Manage Instances and Instances loaded from the database. The error names the Instance and the characters. Setup and Manage Instances show it as a form error. A bad name already in the database stops startup with a message that names the fix (clear the stored Instances and redo Setup, History is kept).
2. **The health check ignores a custom port.** The Dockerfile and `deploy/plumb-deploy.sh` check `127.0.0.1:8080`, but `port` was a setting. Remove the setting. Plumb listens on 8080, and the compose port mapping controls exposure. A config.yml with `port:` fails with "port was removed in 0.1.0: Plumb listens on 8080; change the host side of the compose port mapping instead."
3. **A pre-release tag would also become `latest`.** The `latest` tag rule in `release.yml` is only enabled when the tag has no `-`.

## Tests
- each bad character is rejected, and `pihole-1`, `Pi-hole 2` and unicode names are accepted
- Setup and Manage Instances show the bad-name error, and nothing is saved
- a stored bad name stops startup with the fix
- `port:` in config.yml gives the specific message
- the release rule can't be tested

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.

## Not in this task
- Another port option for use outside Docker
