<p align="center">
  <img src="src/plumb/web/static/favicon.svg" alt="" width="72" height="72">
</p>

<h1 align="center">plumb</h1>

<p align="center"><strong>Every Pi-hole, checked against one true Primary.</strong></p>

<p align="center">
  <a href="https://github.com/SimsJM/plumb/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/SimsJM/plumb/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-blue"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue">
  <img alt="Pi-hole v6" src="https://img.shields.io/badge/Pi--hole-v6-blue">
</p>

Plumb watches two or more Pi-hole v6 Instances. One is the **Primary**, the source of truth where you make your edits. The others are **Replicas**. On a schedule, Plumb runs a **Check**: it compares every Replica with the Primary Item by Item and shows each difference as **Drift**. You review it, then either **Revert** the Replica to match the Primary or **Promote** the Replica's version to the Primary. Every change is kept in a **History**, and any entry can be undone.

Plumb compares blocklists, domain rules, groups, clients, local DNS records and CNAME records. It never touches host settings such as interfaces, DHCP, upstream DNS servers or the web server.

<p align="center">
  <img src="docs/img/dashboard.png" alt="The Plumb Dashboard: two Replicas with Drift, one Conflict, and one Replica with Auto-revert on" width="900">
</p>

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Pi-hole setup](#pi-hole-setup)
- [Deploying on Proxmox](#deploying-on-proxmox)
- [Configuration](#configuration)
- [Operations](#operations): upgrading, backups, rollback, monitoring
- [Notifications](#notifications)
- [Agents (MCP)](#agents-mcp)
- [Security](#security)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [How Plumb is built](#how-plumb-is-built)
- [Contributing](#contributing)
- [Roadmap](#roadmap)
- [Licence](#licence)

## Features

- **Review before anything changes.** The Drift view shows the Primary and Replica values side by side, with the changed fields highlighted. Nothing is written until you choose.
  <img src="docs/img/drift.png" alt="The Drift view for pihole-2: a missing blocklist, a changed domain rule with the changed field highlighted, and a Conflict badge" width="900">

- **Little disruption to DNS.** Plumb writes only the Items you select, through Pi-hole's REST API. It never imports a Teleporter backup, which can restart Pi-hole's DNS service, and gravity is rebuilt only when a blocklist changed. The exception is CNAME records: Pi-hole restarts its DNS for about 2 seconds on each CNAME write, so every review that includes one says so. See [ADR 0001](docs/adr/0001-item-level-api-apply.md).
- **Conflicts are caught.** If two Replicas changed the same Item in different ways, Plumb marks it as a Conflict and allows only Revert.
- **Guard against an empty Primary.** If a Revert would delete more than half of a Replica's Items in a Shared setting (and at least 5), the Drift view warns that the Primary may have been reset and asks for a second confirmation. Agents can't override it.
- **Auto-revert, per Replica.** Turn Auto-revert on for a Replica on its page or its Dashboard card (or tick it in Setup, or set `auto_revert: true` under it in `config.yml`). Turning it on while the Replica has Drift shows the writes it will make first. While it's on, Plumb Reverts that Replica's Drift after each Check, so an edit on the Primary reaches that Replica with nothing to click. Conflicts and Promotes still wait for you. It never writes when the Primary didn't answer, the empty-Primary guard still applies, and Drift that comes back after one retry is left for you, since something else is writing to that Replica. A write that fails twice is left for you too, with the error. If the Primary suddenly has far fewer Items in a Shared setting than at the last Check (none, or under half), Auto-revert creates and updates as usual but deletes nothing in that setting until the Primary recovers or you Revert there yourself. It also waits while the Primary has been up less than two minutes, and doesn't count Drift lost to Pi-hole's own weekly gravity run as a loop. What it remembers survives a restart. Each write is a History entry with actor `auto` that you can Undo, and an Undone Item is left as Drift instead of being Reverted again. One `auto_reverted` notification per Check lists what changed.
- **Revert on every Replica.** When two or more Replicas have the same Drift, the Dashboard links to "Review Drift on every Replica". Tick Items, review the write per Replica, then confirm. Each write is its own History entry, an unreachable Replica doesn't stop the others, and the empty-Primary guard applies to each Replica. Promote isn't offered there.
- **History with Undo.** Every Revert, Promote and Undo is recorded with the Item's state before and after, and so is each time someone turns Auto-revert on or off. Undo won't overwrite anything that has changed since.
  <img src="docs/img/history.png" alt="The History page listing Reverts and a Promote, each with before and after values and an Undo button" width="900">

- **Honest results on slow networks.** If a Pi-hole makes a change but answers too late, Plumb reads the Item back before recording the outcome, so History matches what really happened.
- **Notifications when something changes,** not on every Check: when Drift appears or clears, when an Instance stops or starts answering, and when a gravity rebuild fails. Delivery goes through [Apprise](https://github.com/caronc/apprise), so Gotify, ntfy, Discord, Home Assistant and about 100 other services work.
- **Agent-ready.** A built-in [MCP](https://modelcontextprotocol.io) server lets an AI agent run Checks and read Drift. Writes are off by default.
- **Small and self-contained.** One container using about 60 MB of RAM, with SQLite storage. It runs as a non-root user, and the fonts are bundled so the UI works offline.

### Why not Nebula Sync?

[Nebula Sync](https://github.com/lovelaze/nebula-sync) is good at copying one Pi-hole onto another on a timer, with nothing to click. It copies whole categories without showing you what will change, and it has no record of past syncs, so a bad sync can't be undone. Plumb shows you each difference first, writes only the Items you choose, and keeps every change in a History you can Undo. Switch on Auto-revert for a Replica and Plumb applies Primary edits to it without a click, while still keeping History and stopping on Conflicts and an empty Primary.

## Requirements

- Two or more Pi-hole **v6** Instances, each with an app password (see [Pi-hole setup](#pi-hole-setup)).
- Docker with Compose v2, on a machine that **isn't** one of the Pi-holes, so Plumb keeps working when one of them is down.
- Network access from Plumb to each Pi-hole's web port (443, or 80 with `allow_insecure_http`).

## Quick start

```bash
git clone https://github.com/SimsJM/plumb.git && cd plumb
cp .env.example .env                    # the secret key and admin password
cp docker-compose.example.yml docker-compose.yml
mkdir -p config                         # optional: config/config.yml for other settings
docker compose up -d --build
```

Open <http://127.0.0.1:8080> and log in with `PLUMB_ADMIN_PASSWORD`. On first start Plumb opens **Setup**: enter the Primary and at least one Replica, use **Test connection** on each one, then **Finish setup**. Setup only finishes once every Instance answers, accepts its password and returns its settings. The first Check runs straight away.

Setup saves the Instances in the database, with the Pi-hole passwords encrypted with a key derived from `PLUMB_SECRET_KEY` ([ADR 0002](docs/adr/0002-instances-stored-in-database.md)). If you change `PLUMB_SECRET_KEY`, Plumb can't read them any more and opens Setup again with everything except the passwords filled in.

You can list the Instances in `config.yml` instead (see [Configuration](#configuration)). Use one or the other: if both have Instances, Plumb won't start. A minimal `config.yml`:

```yaml
primary:
  name: pihole-1
  url: https://192.168.1.2
  password_env: PIHOLE_1_PASSWORD

replicas:
  - name: pihole-2
    url: https://192.168.1.3
    password_env: PIHOLE_2_PASSWORD
```

Each tagged release also publishes a multi-arch image (`linux/amd64`, `linux/arm64`) to `ghcr.io/simsjm/plumb`. To use it, set `image:` in the compose file and drop `--build`.

## Pi-hole setup

1. **Create an app password on each Pi-hole.** Open **Settings → Web interface / API**, switch to **Expert** mode and click **Configure app password**. Copy the password, then click **Enable new app password**: until you do, it isn't active. Enter it in Setup, or put it in `.env` under the name given by that Instance's `password_env`. A Pi-hole with no password set works too: leave the password blank (or leave out `password_env`), and Plumb warns that anyone on your network can change it.
2. **Allow config writes where they're needed.** Local DNS and CNAME records are part of Pi-hole's config, and an app password can change them only when `webserver.api.app_sudo` is on (**Settings → All settings → Webserver and API**). Test connection and the Dashboard card say when it's off for an Instance. Leaving it off on the Primary is fine if you edit Local DNS there yourself: only Promote and Undo of those records need it.
   - Turn it on for every Replica, so Reverts of these records work.
   - On the Primary it matters only for Promote and Undo. Leave it off there if an agent shares the Primary's app password, so the agent can't change Pi-hole's config.
3. **Use HTTPS.** Pi-hole serves a self-signed certificate. To trust it, copy the certificate part of `/etc/pihole/tls.pem` from the Pi-hole into `./certs/` and set `ca_cert: /certs/<name>.pem`. Setting `verify_tls: false` also works, but Plumb logs a warning on every start.

## Deploying on Proxmox

1. **Create an LXC container.** In the Proxmox UI, choose **Create CT** with a Debian 12 template, unprivileged, 1 core, 512 MB RAM and 4 GB disk. Under **Options → Features**, tick **nesting** and **keyctl**, which Docker needs inside LXC. Or, from the host shell:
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
3. **Run Plumb** using the [quick start](#quick-start).
4. **Reach it from your LAN.** Either put it behind your reverse proxy, or change the port mapping to `"8080:8080"` and keep `auth: builtin`. Set `public_url` so notifications link back to Plumb.
5. **Give the container a fixed address,** either a static IP or a DHCP reservation, so bookmarks and dashboard links keep working.

If a Proxmox upgrade ever breaks Docker inside LXC, the same compose file works unchanged on a small Debian VM.

### Deploying on every push to main

CI's `deploy` job runs after `test`, `integration` and `image` pass on a push to `main`. It runs on a self-hosted runner labelled `plumb-deploy` on the same network as the Plumb container, and connects to it with `ssh plumb-ct "$GITHUB_SHA"`. On the container, that key is locked to a forced command that runs [`deploy/plumb-deploy.sh`](deploy/plumb-deploy.sh). That script only deploys the commit if it's the current tip of `main`. Before anything else it checks that at least 1 GB is free for Docker; if not, it prunes first, and refuses with the `df` line if that isn't enough. It then backs up the database, tags the running image as `plumb:prev`, removes older untagged images and the build cache (otherwise each deploy leaves about 150 MB behind) and unpacks the commit over the tracked files.

Then comes a pre-flight: it builds the new image without replacing the running container and runs `plumb --check` in it with your real `config.yml`, `.env` and database. If that fails (for example a setting the new release removed), the script prints the check's output, puts the previous source and `plumb:local` back and exits 1, and the running container is never touched. Only after the check passes does it run `docker compose up -d`. If `/healthz` then doesn't answer within a minute, it prints the last 40 lines of `docker compose logs plumb` (Plumb's own output, which never includes passwords) and rolls back to `plumb:prev`.

To set up the container's side:

```bash
install -m 755 deploy/plumb-deploy.sh /usr/local/bin/plumb-deploy
# in /root/.ssh/authorized_keys, with the runner's public key:
restrict,command="/usr/local/bin/plumb-deploy \"$SSH_ORIGINAL_COMMAND\"" ssh-ed25519 AAAA... plumb-runner
```

The runner needs an SSH `Host plumb-ct` entry pointing at the container. The installed script doesn't update itself, so after changing `deploy/`, install it again with the `install` command above. Because the repo is public, set **Settings → Actions → General → Fork pull request workflows** to require approval for all external contributors. Otherwise a fork's pull request could run on the self-hosted runner.

## Configuration

All settings live in `config.yml`, which is optional: without it, every setting takes its default and the Instances come from Setup. Secrets live only in environment variables, or encrypted in the database for Instances entered in Setup. The **Settings** page can change `check_interval_seconds`, `public_url`, `check_for_updates`, `notifications` and `history_retention_days` instead. If `config.yml` sets any of them, choose **Manage these here** first: it copies them into the database (notification URLs encrypted), and from then on the saved values win, so remove those keys from `config.yml`. Plumb checks the config on startup and exits with a message that names the bad field.

| Key | Default | What it does |
|---|---|---|
| `check_interval_seconds` | `300` | How often a Check runs. Checks only read, so every 5 minutes is cheap. |
| `bind` | `127.0.0.1` | Which address Plumb listens on. The Docker image sets `PLUMB_BIND=0.0.0.0`, and the compose port mapping controls exposure. Plumb always listens on port 8080; to use another port, change the host side of the compose port mapping (for example `"9090:8080"`). |
| `public_url` | none | Used for links in notifications. An `https://` URL also marks the session cookie as Secure. |
| `auth` | `builtin` | `builtin` is Plumb's own login. `none` is only for use behind an authenticating reverse proxy, and logs a warning. |
| `database` | `/data/plumb.db` | The SQLite file holding History, Instance state and the Instances entered in Setup. |
| `primary`, `replicas[]` | from Setup | Each takes `name` and `url`, plus optional `password_env` (leave it out for a Pi-hole with no password), `ca_cert`, `verify_tls`, `allow_insecure_http` and, on Replicas only, `auto_revert` (default `false`). Leave both out to use Setup instead. To manage `config.yml` Instances in the UI, choose **Manage these in the UI** on the Dashboard: it copies them, passwords included, into the database. Then remove `primary` and `replicas` from `config.yml` (Plumb ignores them once the database has Instances) and delete the password variables from `.env`. |
| `notifications.urls` | `[]` | Apprise URLs. |
| `notifications.events.*` | all `true` | Switches for `drift_found`, `drift_cleared`, `instance_unreachable`, `login_failed`, `instance_recovered`, `gravity_failed` and `auto_reverted`. |
| `mcp.allow_writes` | `false` | Lets agents Revert, Promote and Undo through `/mcp`. |
| `history_retention_days` | none | Delete History older than this many days, once a day. Leave it out to keep everything. Also on the Settings page, which asks before deleting anything. |
| `check_for_updates` | `true` | Once a day, asks GitHub for the latest Plumb release and shows a notice in the menu when it's newer than yours. Nothing about your install is sent. |

| Environment variable | |
|---|---|
| `PLUMB_SECRET_KEY` | Required. Signs session cookies and encrypts the Pi-hole passwords entered in Setup. |
| `PLUMB_ADMIN_PASSWORD` | Required when `auth: builtin`. |
| `PLUMB_CONFIG` | The config path. Defaults to `/config/config.yml`. |
| `PLUMB_BIND` | Overrides `bind`. |
| `PLUMB_MCP_TOKEN` | Optional. Turns on `/mcp` for agents. |
| `PLUMB_MCP_READ_TOKEN` | Optional. A second `/mcp` token that reaches only the read tools, even with `mcp.allow_writes: true`. Use it for agents that only report. |
| *each `password_env`* | That Instance's Pi-hole app password. |

Plumb reads `.env` only when its container is created. After changing it, run `docker compose up -d --force-recreate`.

## Operations

### Upgrading

When a newer release is out, the menu says so and links to its release notes.

```bash
git pull && docker compose up -d --build        # from source
docker compose pull && docker compose up -d     # from the published image
```

To check your config against a new version before replacing the running container, build it and run `docker compose build plumb && docker compose run --rm --no-deps plumb plumb --check`. It prints `Plumb config OK` and exits 0, or prints why Plumb can't start and exits 2. Stored passwords that can't be read (a changed `PLUMB_SECRET_KEY`) give a warning, not an error, because Plumb then starts in Setup.

Your config, `.env` and database are kept across upgrades. Plumb creates any missing database tables on startup. Back up the database first (see below).

### Backups

Everything worth keeping is in `config.yml`, `.env` and `data/plumb.db`. The database runs in WAL mode, so don't copy the file while Plumb is running. Use SQLite's own backup from inside the container instead:

```bash
docker exec plumb python -c "import sqlite3; sqlite3.connect('/data/plumb.db').backup(sqlite3.connect('/data/plumb.db.bak'))"
```

### Rollback

Before upgrading from source, tag the running image so you can go back to it:

```bash
docker tag plumb:local plumb:prev               # before the upgrade
docker tag plumb:prev plumb:local && docker compose up -d   # to roll back
```

### Monitoring

- `GET /healthz` returns `{"status":"ok"}` without logging in. Use it for dashboard status dots and uptime monitors. It answers `GET` only, so a monitor that sends `HEAD` will see a 405.
- The image has a Docker `HEALTHCHECK` built in, so `docker ps` shows whether Plumb is healthy.
- The logs (`docker compose logs plumb`) record each skipped Check and each unreachable Instance with the reason, for example `Replica unreachable: pihole-2: ReadTimeout`.

## Notifications

```yaml
notifications:
  urls:
    - gotify://gotify.lan/AbCdEf123                 # Gotify app token
    - ntfy://ntfy.sh/my-plumb-topic                 # ntfy topic
    - discord://WEBHOOK_ID/WEBHOOK_TOKEN            # Discord webhook
    - hassio://homeassistant.lan/LONG_LIVED_TOKEN   # Home Assistant
```

## Agents (MCP)

Plumb includes an [MCP](https://modelcontextprotocol.io) server, so an AI agent can look after your Pi-holes. It's served at `/mcp` on the same port, over streamable HTTP, and shares the UI's lock, History and notifications.

- **Switch it on** by setting `PLUMB_MCP_TOKEN` (at least 24 characters). Without it, `/mcp` doesn't exist.
- **A read-only token:** set `PLUMB_MCP_READ_TOKEN` too (at least 24 characters, different from `PLUMB_MCP_TOKEN`) and give it to agents that only need to look. It never reaches `revert`, `promote` or `undo`. It also turns `/mcp` on by itself.
- **Read tools are always available:** `get_status`, `run_check`, `list_drift` and `list_history`.
- **Write tools appear only with `mcp.allow_writes: true`:** `revert`, `promote` and `undo`. Agents follow the same rules as the UI: a Conflict can't be promoted, and anything that changed since the last Check is skipped. Every change is recorded in History with the actor `agent`, so you can undo it in the UI.

To connect Claude Code:

```bash
claude mcp add --transport http plumb http://plumb.lan:8080/mcp \
  --header "Authorization: Bearer $PLUMB_MCP_TOKEN"
```

Any other MCP client, including a Hermes agent, needs the same two things: the URL `http://<plumb>:8080/mcp` and the header `Authorization: Bearer <token>`. Clients that only speak stdio can use a bridge: `npx mcp-remote http://<plumb>:8080/mcp --header "Authorization: Bearer <token>"`.

## Security

- Plumb holds app passwords with write access to your DNS, so treat access to Plumb as access to your Pi-holes.
- By default Plumb listens on localhost only. `auth: none` is safe only behind an authenticating proxy.
- Every POST needs a CSRF token, and the session cookie is `HttpOnly` and `SameSite=Strict`.
- The container runs as uid 10001, not root.
- When `allow_writes` is on, the MCP token has the same power as the admin password. Keep it in `.env`, and serve Plumb over HTTPS through your proxy if agents reach it across the network.
- Using plain `http://` to reach a Pi-hole needs `allow_insecure_http: true`, because otherwise the app password would cross your network unencrypted.
- If a Pi-hole has no API password at all, Plumb still works with it, but logs a warning on every Check: anyone on your network can change that Pi-hole.

To report a vulnerability, see [SECURITY.md](SECURITY.md): use a private [security advisory](https://github.com/SimsJM/plumb/security/advisories/new), not a public issue.

## Troubleshooting

| What you see | What it means and what to do |
|---|---|
| `Check skipped: Primary <name>: authentication failed`, or **Login failed** on the Dashboard | That Pi-hole rejected its app password, and a `login_failed` notification was sent. If the Instances are managed in the UI, Edit it on the Dashboard and enter the password again. Otherwise: Make sure you clicked **Enable new app password** after creating it, that the right password is under the right `password_env`, and then run `docker compose up -d --force-recreate`. |
| `Replica unreachable: <name>: ReadTimeout` | The Replica answered too slowly (Plumb waits 10 seconds). Check the load on the machine it runs on, because a busy host slows every container on it. |
| A Revert says `<name> unreachable (ReadTimeout)` | The write timed out, and when Plumb read the Item back it hadn't changed. Run the Check again. If the change landed after all, the Drift will be gone. |
| The Drift view warns "The Primary has almost no <setting>" | Most of that Replica's Items aren't on the Primary, which usually means the Primary was reset or reinstalled. Promote the Items, or restore the Primary, rather than Reverting. If you really mean to delete them, tick the confirmation in the review box. |
| A Drift keeps coming back after a Revert | Something else is writing to that Replica, such as Teleporter, Nebula Sync or a person in the Pi-hole UI. Make edits only on the Primary. |
| `The Primary's <setting> dropped from N to M since the last Check` | Auto-revert saw the Primary lose most (or all) of its Items in that setting, so it won't delete them on the Replicas. If the Primary was reset, restore it, or Promote the Items. If you removed them on purpose, Revert them on one Replica yourself: Auto-revert then carries on. |
| `Auto-revert couldn't write <item> to <replica>: <message>` | The write failed twice, so Auto-revert stopped trying that Item until its Drift changes. The message is Pi-hole's answer. For a permissions error, see the next entry. |
| Reverting a local DNS or CNAME record fails with a permissions error | Turn on `webserver.api.app_sudo` on that Pi-hole (see [Pi-hole setup](#pi-hole-setup)). |
| `deploy refused: Plumb config check failed` in the CI log | The new release can't start with your config, and the deploy stopped before touching the running container. The lines below it say why, for example a removed setting in `config.yml`. Fix it, then deploy again. If it says `A stored Instance is invalid`, start the previous version, rename that Instance on the Dashboard (Edit), then upgrade. As a last resort, stop Plumb, run `sqlite3 data/plumb.db 'DELETE FROM instances'` and redo Setup; History is kept. |
| Plumb exits on startup | The last log line names the bad config field or the missing environment variable. |

## Development

```bash
uv sync
uv run pytest                                          # unit tests
uv run ruff check . && uv run ruff format --check .
PLUMB_INTEGRATION=1 uv run pytest tests/integration    # needs Docker: two real Pi-holes
```

CI runs the lint checks, the unit tests, the integration tests against two real Pi-hole containers, and an image build check on every pull request and every push to `main`. Pushing a `v*` tag publishes the image to GHCR.

UI colours, type and spacing come from [`docs/design-system/`](docs/design-system/README.md). After editing `tokens.json`, run `uv run python scripts/build_tokens_css.py`.

Design docs: [glossary](GLOSSARY.md) · [spec](docs/SPEC.md) · [API notes](docs/API-NOTES.md) · [ADRs](docs/adr/).

## How Plumb is built

I built Plumb to solve my own problem: keeping my Pi-holes in step without the risk of a blind sync. I'm reasonably technical but not a developer, so I built it with AI coding agents (Claude Code). I wrote the spec, the design decisions and the glossary, with AI helping to draft them, and I read every pull request before merging. The agents wrote the code and tests (34 of the 36 non-merge commits on `main` as of 28 November 2026). Every change runs through unit tests and integration tests against real Pi-hole containers, and Plumb runs every day on my own Pi-holes. As with any small project, read the code and keep backups: History and Undo help, but they don't replace one. Plumb uses no AI at runtime, and its MCP server only talks to an agent you choose. I hope it's useful to you too.

## Contributing

Bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests and the rules we follow, and [CHANGELOG.md](CHANGELOG.md) for what changed in each release.

## Roadmap

See [ROADMAP.md](docs/ROADMAP.md) for what's next.

## Licence

[MIT](LICENSE)
