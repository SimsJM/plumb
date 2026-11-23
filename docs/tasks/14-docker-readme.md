# Task 14: Docker image and README

## Goal
A small Docker image that runs as non-root, a working compose example, and a README good enough for a portfolio.

## Files
- `Dockerfile`, `.dockerignore`
- `docker-compose.example.yml`, `.env.example`
- `README.md`
- Read only: `config.example.yml`, `pyproject.toml`, `GLOSSARY.md`

## Dockerfile
- **Builder stage:** `python:3.12-slim` with `uv`. Run `uv sync --frozen --no-dev` into `/app/.venv`.
- **Runtime stage:** `python:3.12-slim`.
  - Copy the venv and `src/`.
  - Create user `drift` (uid 10001) and switch to it with `USER drift`.
- **Environment:** `ENV DRIFT_CONFIG=/config/config.yml DRIFT_BIND=0.0.0.0` (in a container, the port mapping controls exposure).
- **Volumes:** `/config` (read-only in compose), `/data` and `/certs`.
- `EXPOSE 8080`
- **Healthcheck:** `HEALTHCHECK CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8080/healthz')" || exit 1`
- `CMD ["drift-catcher"]`
- **`.dockerignore`:** excludes `.git`, `.venv`, `tests`, `*.db`, `.env` and `config.yml`.

## docker-compose.example.yml
- One service, `drift-catcher`, built from `.`.
- **Ports:** `"127.0.0.1:8080:8080"`, with a comment on how to expose it more widely behind a proxy.
- **Volumes:** `./config.yml:/config/config.yml:ro`, `./data:/data` and `./certs:/certs:ro`.
- `env_file: .env`, and `restart: unless-stopped`.
- **`.env.example`:** `DRIFT_SECRET_KEY=` (with a comment: generate it with `python -c "import secrets;print(secrets.token_urlsafe(32))"`), `DRIFT_ADMIN_PASSWORD=`, `PIHOLE1_PASSWORD=` and `PIHOLE2_PASSWORD=`.

## README.md sections
1. **What it is:** one paragraph built around the glossary words (Primary, Replica, Drift, Revert, Promote, Undo).
2. **Why not Nebula Sync:**
   - Drift Catcher is review-first.
   - It applies Item by Item with no DNS restarts (link ADR 0001).
   - It has a History with Undo.
   - It notifies on state changes.
3. **Quick start:** copy the example files, fill in `.env`, then `docker compose up -d`.
4. **Pi-hole setup:**
   - Create an app password on each Instance (Settings → Web interface/API, Expert mode).
   - Enable `webserver.api.app_sudo` if Local DNS or CNAME writes fail with a permissions error.
   - How to get the self-signed certificate for `ca_cert`.
5. **Configuration reference:** a table of every key in `config.example.yml`.
6. **Notifications:** Apprise URL examples for Gotify, ntfy, Discord and Home Assistant.
7. **Security notes:**
   - `auth: none` only behind an authenticating proxy.
   - The default bind is localhost.
   - Avoid `allow_insecure_http` / `verify_tls: false`.
8. **Running on Proxmox:** an LXC container with `nesting=1` and Docker installed, or a small VM. Same image either way.
9. **Development:** `uv sync`, `uv run pytest`, and how to run the integration tests (task 15).
10. **Roadmap:** link `docs/ROADMAP.md`.

## Done when
- `docker build -t drift-catcher .` succeeds.
- `docker run --rm drift-catcher id -u` prints `10001`.
- `docker run --rm -e DRIFT_CONFIG=/nope drift-catcher` exits with a clear `ConfigError` message, not a traceback.
  - If it shows a traceback, make `main.run()` catch `ConfigError`, print the message to stderr and `sys.exit(2)`.
- The image is under 250 MB (`docker image ls`).
