# plumb

**Every Pi-hole, checked against one true Primary.**

Plumb watches two or more Pi-hole v6 Instances. One is the **Primary**, the source of truth where you make your edits. The others are **Replicas**. On a schedule, Plumb runs a **Check**: it compares every Replica with the Primary Item by Item (blocklists, domain rules, groups, clients, local DNS and CNAME records) and shows each difference as **Drift**. You review it and either **Revert** the Replica to match the Primary, or **Promote** the Replica's version to the Primary. Every change is kept in a **History**, and any entry can be **undone**.

## Why not Nebula Sync?

[Nebula Sync](https://github.com/lovelaze/nebula-sync) is good at copying one Pi-hole onto another on a timer. Plumb does something different:

- **Review first.** Nothing changes until you choose. The Drift view shows the Primary and Replica values side by side, with the changed fields highlighted.
- **No disruption.** Plumb writes only the Items you select, through Pi-hole's REST API. It doesn't import a Teleporter backup, so DNS isn't restarted, web sessions aren't logged out, and gravity is only rebuilt when a blocklist changed. See [ADR 0001](docs/adr/0001-item-level-api-apply.md).
- **Host settings stay put.** Interfaces, DHCP, upstream DNS servers and the web server are never compared or touched.
- **Conflicts are caught.** If two Replicas changed the same Item differently, Plumb marks it as a Conflict and only allows Revert.
- **History with Undo.** Every Revert, Promote and Undo is recorded with the Item's state before and after. Undo refuses to overwrite anything that changed since.
- **Notifications on changes, not on every Check.** It notifies you when Drift appears or clears, when an Instance stops or starts answering, and when a gravity rebuild fails. Delivery goes through [Apprise](https://github.com/caronc/apprise), so Gotify, ntfy, Discord, Home Assistant and about 100 other services work.

## Quick start (Docker)

```bash
git clone https://github.com/SimsJM/plumb.git && cd plumb
cp .env.example .env                    # the secret key and admin password
cp docker-compose.example.yml docker-compose.yml
mkdir -p config                         # optional: config/config.yml for other settings
docker compose up -d --build
```

Open <http://127.0.0.1:8080> and log in with `PLUMB_ADMIN_PASSWORD`. On first start Plumb opens **Setup**: enter the Primary and at least one Replica, use **Test connection** on each one, then **Finish setup**. Setup only finishes once every Instance answers, accepts its password and returns its settings. The first Check runs straight away.

Setup saves the Instances in the database, with the Pi-hole passwords encrypted with a key derived from `PLUMB_SECRET_KEY` ([ADR 0002](docs/adr/0002-instances-stored-in-database.md)). If you change `PLUMB_SECRET_KEY`, Plumb can't read them any more and opens Setup again with everything except the passwords filled in.

You can list the Instances in `config.yml` instead (see [Configuration](#configuration)). Use one or the other: if both have Instances, Plumb won't start.

## Pi-hole setup

1. On **each** Pi-hole, open **Settings → Web interface / API**, switch to **Expert** mode, and create an **app password**. Enter it in Setup, or put it in `.env` under the name that config's `password_env` uses. A Pi-hole with no password set works too: leave the password blank (or leave out `password_env`), and Plumb warns that anyone on your network can change it.
2. If writing Local DNS or CNAME records fails with a permissions error, turn on `webserver.api.app_sudo` on that Pi-hole (Settings → All settings → Webserver and API). App passwords can only change Pi-hole's config when this is on.
3. **HTTPS:** Pi-hole serves a self-signed certificate. To trust it, copy it out of the Pi-hole (`/etc/pihole/tls.pem`, the certificate part) into `./certs/` and set `ca_cert: /certs/<name>.pem`. Setting `verify_tls: false` also works, but it's logged as a warning.

## Deploying on Proxmox

Plumb is one small container (about 60 MB of RAM). Run it **off** the Pi-holes, so it keeps working when one of them is down.

1. **Create an LXC container.** In the Proxmox UI, choose Create CT from a Debian 12 template, unprivileged, 1 core, 512 MB RAM and 4 GB disk. Under **Options → Features**, tick **nesting** and **keyctl**, which Docker needs inside LXC. Or from the host shell:
   ```bash
   pveam update && pveam available | grep debian-12      # then: pveam download local <name>
   pct create 120 local:vztmpl/<debian-12-standard ... .tar.zst> \
     --hostname plumb --cores 1 --memory 512 --rootfs local-lvm:4 \
     --net0 name=eth0,bridge=vmbr0,ip=dhcp --unprivileged 1 --features nesting=1,keyctl=1
   pct start 120 && pct enter 120
   ```
2. **Install Docker** inside the container:
   ```bash
   apt update && apt install -y curl git && curl -fsSL https://get.docker.com | sh
   ```
3. **Run Plumb** with the quick start above. If you publish the image, use the `image: ghcr.io/simsjm/plumb:latest` line in the compose file and skip `--build`.
4. **Reach it from your LAN:** either put it behind your reverse proxy, or change the port mapping to `"8080:8080"` and keep `auth: builtin`. Set `public_url` so notifications link back to it.
5. **Update:** `git pull && docker compose up -d --build`, or `docker compose pull && docker compose up -d`.

If a Proxmox upgrade ever breaks Docker inside LXC, the same compose file works unchanged on a small Debian VM.

## Configuration

All settings live in `config.yml`, which is optional: without it, every setting takes its default and the Instances come from Setup. Secrets live only in environment variables, or encrypted in the database for Instances entered in Setup.

| Key | Default | What it does |
|---|---|---|
| `check_interval_seconds` | `300` | How often a Check runs. Checks only read, so 5 minutes is cheap. |
| `bind` / `port` | `127.0.0.1` / `8080` | Where Plumb listens. The Docker image sets `PLUMB_BIND=0.0.0.0`, and the compose port mapping controls exposure. |
| `public_url` | none | Used for links in notifications. Making it `https://` also marks the session cookie as Secure. |
| `auth` | `builtin` | `builtin` means Plumb's own login. `none` is only for use behind an authenticating reverse proxy, and logs a warning. |
| `database` | `/data/plumb.db` | SQLite file holding History and Instance state. |
| `primary`, `replicas[]` | from Setup | Each takes `name` and `url`, plus optional `password_env` (leave it out for a Pi-hole with no password), `ca_cert`, `verify_tls` and `allow_insecure_http`. Leave both out to use Setup instead. |
| `notifications.urls` | `[]` | Apprise URLs. |
| `mcp.allow_writes` | `false` | Lets agents Revert, Promote and Undo through `/mcp`. |
| `notifications.events.*` | all `true` | Switches for `drift_found`, `drift_cleared`, `instance_unreachable`, `instance_recovered` and `gravity_failed`. |

| Environment variable | |
|---|---|
| `PLUMB_SECRET_KEY` | Required. Signs session cookies and encrypts the Pi-hole passwords entered in Setup. |
| `PLUMB_ADMIN_PASSWORD` | Required when `auth: builtin`. |
| `PLUMB_CONFIG` | The config path (default `/config/config.yml`). |
| `PLUMB_BIND` | Overrides `bind`. |
| `PLUMB_MCP_TOKEN` | Optional. Turns on `/mcp` for agents. |
| *each `password_env`* | That Instance's Pi-hole app password. |

## Notifications

```yaml
notifications:
  urls:
    - gotify://gotify.lan/AbCdEf123          # Gotify app token
    - ntfy://ntfy.sh/my-plumb-topic          # ntfy topic
    - discord://WEBHOOK_ID/WEBHOOK_TOKEN     # Discord webhook
    - hassio://homeassistant.lan/LONG_LIVED_TOKEN   # Home Assistant
```

## Agents (MCP)

Plumb includes an [MCP](https://modelcontextprotocol.io) server, so an AI agent can look after your Pi-holes. It's served at `/mcp` on the same port, over streamable HTTP, and shares the UI's lock, History and notifications.

- **Switch it on** by setting `PLUMB_MCP_TOKEN` (at least 24 characters). Without it, `/mcp` doesn't exist.
- **Read tools are always available:** `get_status`, `run_check`, `list_drift` and `list_history`.
- **Write tools appear only with `mcp.allow_writes: true`:** `revert`, `promote` and `undo`. Agents follow the same rules as the UI: a Conflict can't be promoted, and anything that changed since the last Check is skipped. Every change is recorded in History with actor `agent`, so you can Undo it in the UI.

Connect Claude Code:

```bash
claude mcp add --transport http plumb http://plumb.lan:8080/mcp \
  --header "Authorization: Bearer $PLUMB_MCP_TOKEN"
```

Any other MCP client, a Hermes agent included, needs the same two things: the URL `http://<plumb>:8080/mcp` and the header `Authorization: Bearer <token>`. Clients that only speak stdio can bridge with `npx mcp-remote http://<plumb>:8080/mcp --header "Authorization: Bearer <token>"`.

## Security notes

- Plumb holds app passwords with write access to your DNS. Treat access to it as access to your Pi-holes.
- Plumb listens on localhost by default. `auth: none` is only safe behind an authenticating proxy.
- Every POST needs a CSRF token, and the session cookie is `HttpOnly` and `SameSite=Strict`.
- The MCP token grants the same power as the admin password when `allow_writes` is on. Keep it in `.env`, and serve Plumb over HTTPS (through your proxy) if agents reach it across the network.
- Plain `http://` to a Pi-hole needs `allow_insecure_http: true`, because the app password would otherwise cross your network unencrypted.

## Development

```bash
uv sync
uv run pytest                                    # unit tests
uv run ruff check . && uv run ruff format --check .
PLUMB_INTEGRATION=1 uv run pytest tests/integration   # needs Docker: two real Pi-holes
```

UI colours, type and spacing come from [`docs/design-system/`](docs/design-system/README.md). After editing `tokens.json`, run `uv run python scripts/build_tokens_css.py`.

Design docs: [glossary](GLOSSARY.md) · [spec](docs/SPEC.md) · [roadmap](docs/ROADMAP.md) · [API notes](docs/API-NOTES.md).

## Licence

MIT
