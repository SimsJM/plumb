# Task 28: Harden the homelab deploy

## Goal
A deploy failed three ways in one day: the disk filled (an obscure `sqlite3 disk I/O error`), a release removed `port` so Plumb refused the maintainer's `config.yml`, and CI only said "failed its health check". Catch these before the running container is touched, and explain them.

## Files
- `src/plumb/main.py`, `src/plumb/setup.py`
- `deploy/plumb-deploy.sh`
- `README.md`, `CHANGELOG.md`, `docs/tasks/README.md`
- `tests/unit/test_check.py`, `tests/unit/test_setup.py`

## Behaviour
1. **`plumb --check`.** Runs the same startup loading as `run()` (`load_config`, the database and schema, the stored Instances) without serving. It prints `Plumb config OK` and exits 0. A `ConfigError` prints `Plumb can't start: ...` and exits 2. Unreadable stored passwords (`PasswordsUnreadable`) are OK with a warning, because startup opens Setup in that case.
2. **Pre-flight.** After unpacking, the script builds the image with `docker compose build plumb` and runs `docker compose run --rm --no-deps -T plumb plumb --check` against the real mounts and `.env`. On failure it prints the output, restores the previous source and `plumb:local`, and exits 1 without touching the running container. `run` publishes no ports, so it can't clash with the running one.
3. **Disk check.** Under 1 GB free on Docker's filesystem: prune first; still under: exit 1 and show the `df` line.
4. **Logs on failure.** A failed health check prints `docker compose logs --tail 40 plumb` before the rollback.
5. **Stored-Instance message.** Points to the previous version and Edit on the Dashboard, not `DELETE FROM instances`. The README keeps the DELETE route as a last resort.
6. **Docs.** README deploy section, Troubleshooting row, Upgrading note; CHANGELOG entry.

## Tests
- `--check` on a good config exits 0; `port:` exits 2 with the message; a bad stored Instance exits 2; unreadable passwords pass with a warning
- the stored-name test asserts the new message
- the script is checked with `sh -n` and shellcheck; Docker isn't available to run it

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unit` passes.

## Not in this task
- A `check` subcommand, a dry-run for the deploy script, or checking that Pi-holes answer
