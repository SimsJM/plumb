# Task 15: Integration tests and CI

## Goal
Prove the whole thing works against **real** Pi-hole v6 containers, and fix any API detail that earlier tasks guessed wrong.

## Files
- `tests/integration/docker-compose.yml`
- `tests/integration/test_end_to_end.py`
- `tests/integration/conftest.py`
- `docs/API-NOTES.md`: record every place where the real API differed from task 04
- `.github/workflows/ci.yml`: add an integration job
- `pyproject.toml`: add the pytest marker `integration`
- Fixes in `pihole.py` / `items.py` **only** where the real API differs

## Pi-hole containers
- **Two services, `primary` and `replica`:** image `pihole/pihole:<pinned 2025.x or newer v6 tag>`. Pin an exact tag, never `latest`.
- **Environment:** `FTLCONF_webserver_api_password: testpass` and `FTLCONF_webserver_api_app_sudo: "true"`.
- **Ports:** map HTTPS to `127.0.0.1:18443` (primary) and `127.0.0.1:28443` (replica).
- **`conftest.py`:**
  - Runs `docker compose up -d` and polls `/api/auth` until it responds (timeout 120s).
  - Builds an `AppConfig` with `verify_tls: false` for both.
  - Runs `docker compose down -v` at the end.
- **Skip all tests** unless the env var `DRIFT_INTEGRATION=1` is set.

## The end-to-end test
Use the real `PiholeClient`, `Runner`, `HistoryStore` (on `tmp_path`) and a recording fake `send` for notifications.

1. **Seed the Primary** with:
   - a group `kids`
   - a blocklist assigned to `kids` and Default
   - an exact deny domain, plus a regex deny domain `(^|\.)ads\.example\.com$`
   - a client `192.168.50.0/24` in `kids`
   - a Local DNS record `192.168.50.10 nas.lan`
   - a CNAME `files.lan,nas.lan`
2. Run `runner.check()`. Every Primary Item should show as MISSING on the Replica.
3. Revert everything. Then `check()` again → no Drift, and `drift_cleared` emitted.
4. **Make Drift on the Replica directly** with the client:
   - add an extra allow domain
   - change the blocklist's comment
   - remove `kids` from the client
5. `check()` → exactly those three Drift entries, with the right kinds.
6. Promote the extra allow domain → it's now on the Primary.
7. Undo that Promote → it's gone from the Primary.
8. Revert the remaining Drift → `check()` shows none.
9. **Sessions:** `GET /api/auth/sessions` on both containers, with a fresh session → only that session exists. No leaked sessions.
10. **Recovery:** stop the replica container → `check()` emits `instance_unreachable`. Start it again, wait for it, `check()` → `instance_recovered`.

## CI
- Add an `integration` job on `ubuntu-latest` that needs `test`.
- It runs `DRIFT_INTEGRATION=1 uv run pytest tests/integration -m integration`.
- Timeout: 15 minutes.

## Done when
- `DRIFT_INTEGRATION=1 uv run pytest tests/integration` passes locally.
- `docs/API-NOTES.md` lists every correction you made (or says "no differences found").
- The unit tests still pass.
