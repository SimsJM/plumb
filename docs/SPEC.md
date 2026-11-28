# Plumb: Build Spec (v0.1)

Plumb is a self-hosted web app that compares several Pi-hole v6 Instances against one Primary. It shows every difference (Drift), and lets a person resolve each one by reverting it on the Replica or promoting it to the Primary. Every change it makes is recorded in a History that can be undone.

**Read first:** `GLOSSARY.md` (use these exact terms in code, UI text and docs: `Primary`, `Replica`, `Drift`, `Conflict`, `Revert`, `Promote`, `Undo`, `Check`, `History`, `Item`, `Shared setting`, `Host setting`), `docs/adr/0001-item-level-api-apply.md`, `docs/ROADMAP.md`.

**Rules for the implementer**
- Build only what is in this spec. Anything in ROADMAP v0.2 or "Later" is out of scope.
- Never use Pi-hole's Teleporter endpoints (see ADR 0001).
- The Pi-hole API details below come from the v6 docs as best known. Verify every endpoint and payload against `/api/docs` on the integration-test Pi-hole containers. Where reality differs, follow reality and note it in `docs/API-NOTES.md`.
- Prefer the standard library and the listed dependencies. Do not add others without a written reason in the PR or commit message.

---

## 1. Stack

| Concern | Choice |
|---|---|
| Language | Python 3.12+ |
| Packaging | `uv`, `pyproject.toml`, src layout |
| Web | FastAPI, Jinja2 templates, htmx (vendored into `static/`, no CDN, because it must work offline) |
| HTTP client | `httpx` (async) |
| Config | YAML (`PyYAML`), validated with `pydantic` v2 |
| Storage | `sqlite3` (stdlib) |
| Notifications | `apprise` |
| Sessions | Starlette `SessionMiddleware` (signed cookie) |
| Server | `uvicorn` |
| Lint/format | `ruff` |
| Tests | `pytest`, `pytest-asyncio`, `respx` |
| Licence | MIT |

## 2. Project layout

```
plumb/
├── pyproject.toml
├── Dockerfile
├── docker-compose.example.yml
├── config.example.yml
├── README.md
├── GLOSSARY.md
├── docs/  (adr/, ROADMAP.md, SPEC.md, API-NOTES.md)
├── src/plumb/
│   ├── main.py        # app factory, lifespan starts the Check scheduler
│   ├── config.py      # pydantic models + YAML/env loading + validation
│   ├── pihole.py      # PiholeClient: session login/logout, read/write per Shared setting
│   ├── items.py       # Item model, identity keys, normalisation per Shared setting
│   ├── diff.py        # Check logic: compare Replicas to Primary, detect Conflicts
│   ├── apply.py       # Revert / Promote / Undo, operation ordering
│   ├── runner.py      # scheduler, global lock, gravity in the background, ties modules together
│   ├── history.py     # SQLite schema + queries
│   ├── notify.py      # state-transition events -> apprise
│   ├── auth.py        # login, session, CSRF
│   └── web/
│       ├── routes.py
│       ├── templates/
│       └── static/htmx.min.js
└── tests/
    ├── fakes.py       # in-memory FakePihole for tests
    ├── unit/
    └── integration/   # docker-compose.yml with two Pi-hole containers
```

## 3. Configuration

Configuration is one YAML file (path from `PLUMB_CONFIG`, default `/config/config.yml`). Secrets never go in the YAML. They are referenced by env var name.

The file is optional. When it's missing or empty, or the path is a directory (Docker creates one when a mounted file doesn't exist), every setting takes its default. The Instances can come from the YAML or from **Setup** in the UI (§3.1), never both: if both have Instances, startup fails with a `ConfigError`. `password_env` is optional, and leaving it out means the Pi-hole has no API password.

```yaml
check_interval_seconds: 300
bind: 127.0.0.1          # default; must be set explicitly to listen elsewhere
port: 8080
public_url: https://drift.lan   # optional; used for links in notifications
auth: builtin            # builtin | none
database: /data/plumb.db

primary:
  name: pihole1
  url: https://192.168.1.2
  password_env: PIHOLE1_PASSWORD   # Pi-hole app password
  ca_cert: /certs/pihole1.pem      # optional: trust a self-signed cert

replicas:
  - name: pihole2
    url: https://192.168.1.3
    password_env: PIHOLE2_PASSWORD
    verify_tls: false              # optional explicit opt-out; logged as a warning
    auto_revert: false             # optional, Replicas only (v0.2, see §7.1)
  - name: pihole3
    url: http://192.168.1.4
    password_env: PIHOLE3_PASSWORD
    allow_insecure_http: true      # required for any http:// URL; logged as a warning

notifications:
  urls:                            # any Apprise URLs
    - gotify://gotify.lan/TOKEN
    - discord://WEBHOOK_ID/WEBHOOK_TOKEN
  events:                          # each defaults to true
    drift_found: true
    drift_cleared: true
    instance_unreachable: true
    instance_recovered: true
    gravity_failed: true
    auto_reverted: true
```

Env vars: `PLUMB_CONFIG`, `PLUMB_SECRET_KEY` (session signing and Setup password encryption, required), `PLUMB_ADMIN_PASSWORD` (required when `auth: builtin`), plus each `password_env`.

### 3.1 Setup

See `docs/tasks/16-setup.md` and ADR-0002. In short:

- **When it's offered.** Setup runs while no Primary is configured, or while the passwords stored by Setup can't be decrypted (`PLUMB_SECRET_KEY` changed). In the second case, names, URLs and TLS options are pre-filled. Until then, every page redirects to `/setup`, the scheduler runs no Checks, and MCP tools fail with "Plumb isn't set up yet".
- **Access.** Setup sits behind the normal login (or `auth: none`).
- **The page.** One page with a Primary section, one or more Replica sections and a single Finish. Each section has a URL, a name (filled in from the URL's host), an optional app password, and the "Don't verify TLS certificate" and "Allow insecure HTTP" checkboxes.
- **Test connection.** It logs in, reads a full snapshot and shows the Item counts. It never writes. A failure says what failed in words, using the Unreachable notice.
- **Finish.** It stays disabled until every section passes. The server validates and tests every Instance again (names and URLs must be unique, and at least one Replica is required), and saves nothing unless all of them pass. Then it saves to the `instances` table (Fernet, with the key derived from `PLUMB_SECRET_KEY` by HKDF; null for no password), runs the first Check and redirects to the Dashboard.

**Startup validation:** fail fast, with a clear message that names the field, when:
- a referenced env var is missing
- an `http://` URL has no `allow_insecure_http: true`
- an Instance name is duplicated
- there are zero Replicas
- `auth: builtin` but `PLUMB_ADMIN_PASSWORD` is unset

**Startup warnings** are logged for: `auth: none`, any `verify_tls: false`, any `allow_insecure_http`, and any `bind` other than `127.0.0.1`.

## 4. Pi-hole API client (`pihole.py`)

**Sessions**: one session per operation, always logged out:
- `async with PiholeClient(instance) as ph:` → `POST /api/auth` `{"password": ...}` → `session.sid`. Send it on every request as the `X-FTL-SID` header.
- On exit, always `DELETE /api/auth`, including after errors.
- Connection error, timeout (10s) or 5xx → raise `InstanceUnreachable`. Pi-hole limits API sessions, so leaked sessions are a real failure mode.

**TLS**: honour `ca_cert` / `verify_tls` per Instance.

**Shared settings: read and write** (verify payloads against `/api/docs`):

| Shared setting | Read | Create / Update / Delete |
|---|---|---|
| Blocklists | `GET /api/lists` → `lists[]` | `POST /api/lists?type={block\|allow}`; `PUT` / `DELETE /api/lists/{address}?type=...` |
| Domain rules | `GET /api/domains` → `domains[]` | `POST /api/domains/{type}/{kind}`; `PUT` / `DELETE /api/domains/{type}/{kind}/{domain}` |
| Groups | `GET /api/groups` → `groups[]` | `POST /api/groups`; `PUT` / `DELETE /api/groups/{name}` |
| Clients | `GET /api/clients` → `clients[]` | `POST /api/clients`; `PUT` / `DELETE /api/clients/{client}` |
| Local DNS | `GET /api/config/dns/hosts` → `"IP HOSTNAME"` strings | `PUT` / `DELETE /api/config/dns/hosts/{urlencoded "IP HOSTNAME"}` |
| CNAMEs | `GET /api/config/dns/cnameRecords` → `"domain,target[,ttl]"` strings | `PUT` / `DELETE /api/config/dns/cnameRecords/{urlencoded value}` |
| Gravity | | `POST /api/action/gravity` (streams output until it finishes) |

URL-encode every path segment. Domains and regexes contain characters that must be encoded.

**Known requirement:** writing `/api/config/*` with an app password probably needs `webserver.api.app_sudo = true` on that Pi-hole. Confirm this, and document it in the README's setup section.

## 5. Items and identity (`items.py`)

Every Item is normalised to: `setting`, `key` (its identity, a tuple), and `fields` (the compared values, a dict). Fields not listed here, such as `id`, `date_added`, `date_modified`, `number`, status counters and `unicode`, are ignored.

| Shared setting | Key | Compared fields |
|---|---|---|
| Blocklists | (address, type) | enabled, comment, groups |
| Domain rules | (domain, type, kind) | enabled, comment, groups |
| Groups | (name,) | enabled, comment |
| Clients | (client,) | comment, groups |
| Local DNS | (ip, hostname) | — |
| CNAMEs | (domain,) | target, ttl |

**Groups are always matched by name.** When an Item is read, convert its `groups` from Pi-hole IDs to a sorted list of group names, using that Instance's own groups list. When writing, convert names back to the *target* Instance's IDs. Group ID 0 ("Default") exists on every Instance and must never be deleted.

A `null` comment and an empty-string comment are equal.

## 6. Check (`diff.py`)

A Check reads every Shared setting from the Primary and from each Replica. It is read-only.

For each Replica and each Item key in the union of the Primary's and that Replica's Items, it produces one of:
- **missing**: on the Primary, not on the Replica
- **extra**: on the Replica, not on the Primary
- **changed**: on both, with different `fields`

That is the Replica's **Drift**. Each Drift entry carries `primary_state` and `replica_state` (the normalised Item, or `None`).

**Conflict:** a Drift entry is a Conflict when the same `(setting, key)` has Drift on two or more Replicas with **different** `replica_state` values, where `None` counts as a state. If every drifted Replica has the same `replica_state`, there's no Conflict. With one Replica, Conflicts never occur.

**Unreachable Instances:**
- **A Replica is unreachable:** mark it `unreachable`, and check the other Replicas as normal.
- **The Primary is unreachable:** skip the whole Check. Keep the last result and mark it `stale`.

**Scheduling:** run on startup, then every `check_interval_seconds`, plus on demand ("Check now"). Use a single global `asyncio.Lock` so that Checks and Applies never overlap. Keep the latest Check result in memory, and persist each Instance's status and Drift fingerprint (a hash of its sorted Drift keys and states) in SQLite so notifications survive a restart.

## 7. Revert, Promote, Undo (`apply.py`)

The user selects Drift entries and picks an action. The action runs under the global lock.

1. **Re-read first.** Fetch the current state from the affected Instances and recompute Drift for the selected entries. Skip any entry whose Drift no longer matches what the user saw, and report it as "changed since you looked".
2. **Revert** (on the Replica): make the Replica's Item equal `primary_state`. That means create if missing, update if changed, delete if extra.
3. **Promote** (to the Primary): make the Primary's Item equal `replica_state`. Refuse for Conflicts. The server enforces this; disabling the button isn't enough.
4. **Order the operations** within one action:
   - group creates and updates first
   - then the other Items
   - group deletes last

   When an Item references a group that doesn't exist on the target and isn't part of the same action, fail that Item with "promote/revert group X first".
5. **Gravity:** if any Blocklist changed on an Instance, run gravity on that Instance once, at the end, in the background. Show its status as `rebuilding` until it finishes. Notify on failure (10 min timeout).
6. **History:** record each Item operation in History, whether it succeeded or failed.
7. Report a result for each Item to the UI.

**Undo** of a History entry:
- Take the Instance's current state for that Item.
- If it doesn't equal the entry's `after`, **refuse**: "changed since; review the current Drift instead".
- Otherwise write `before` (deleting the Item if `before` is `None`), and record it as a new History entry with `action = undo`, `undo_of = <id>`.
- An Undo entry can itself be undone.

### 7.1 Auto-revert (v0.2, `docs/tasks/20-auto-revert.md`)

For a Replica with `auto_revert: true`, every Check (scheduled, on startup, or after an action) does this under the lock, then Checks again:
- Reverts its Drift that isn't a Conflict, with actor `auto`, only when the Primary answered in this Check.
- Skips a whole Shared setting when the Revert would be a mass-delete (the empty-Primary guard), and says why in `auto_reverted`.
- Reverts the same Drift at most twice (once, then one retry). If it comes back again, it's left as Drift and `auto_reverted` points to the Troubleshooting entry "A Drift keeps coming back after a Revert".
- Leaves an Item that a person Undid as Drift until it changes.
- Runs gravity as a manual Revert does. Drift it cleared in the same Check doesn't send `drift_found`.

Hardening (`docs/tasks/20b-auto-revert-hardening.md`):
- Its state (tries per Drift, Undo holds, mass-deletes already notified, gravity stamps, the Primary's baseline) is kept in SQLite, so a restart forgets none of it. Removing, renaming or making Primary an Instance clears that Instance's state.
- **Primary drop hold:** it keeps the Primary's Item counts per Shared setting from the last good Check. When a count falls to 0 from 1 or more, or by more than half, it holds Extra deletions in that setting (creates and updates go ahead) and says so once in `auto_reverted`. The old baseline is kept while held. The hold clears when the Primary recovers to more than half the baseline, or when a person Reverts in that setting on any Replica, which resets the baseline to the current count. With no baseline yet, only the stateless guard applies.
- If the Primary's FTL uptime is under 120 seconds, it skips that Check's writes, silently, and the next Check retries.
- A failed write isn't a try. After 2 failed writes for the same Drift it stops and says why, quoting the error, with a pointer to the `app_sudo` Troubleshooting entry for a permissions failure. Only Drift that comes back after a successful write is called a loop.
- If Drift comes back and the Replica's `gravity.last_update` changed since Plumb's writes settled, Pi-hole ran gravity itself and lost the write, so that return isn't a try. Plumb records the stamp after its own gravity, so its own runs never grant a retry.
`auto_revert` on the Primary is a `ConfigError`, and making a Replica the Primary turns it off.

## 8. History (`history.py`)

```sql
CREATE TABLE history (
  id          INTEGER PRIMARY KEY,
  at          TEXT NOT NULL,          -- ISO 8601 UTC
  actor       TEXT NOT NULL,          -- "admin", "anonymous" when auth: none, "agent", or "auto"
  action      TEXT NOT NULL,          -- revert | promote | undo
  instance    TEXT NOT NULL,          -- Instance written to
  setting     TEXT NOT NULL,
  item_key    TEXT NOT NULL,          -- JSON
  before      TEXT,                   -- JSON or NULL (absent)
  after       TEXT,                   -- JSON or NULL (deleted)
  undo_of     INTEGER REFERENCES history(id),
  ok          INTEGER NOT NULL,
  error       TEXT
);
CREATE TABLE instance_state (
  name             TEXT PRIMARY KEY,
  status           TEXT NOT NULL,     -- ok | drift | unreachable | stale
  drift_fingerprint TEXT,
  last_check_at    TEXT               -- the last Check this Instance answered
);
```

History is kept forever in v0.1. Add the comment `# shortcut: no retention, add retention_days (ROADMAP v0.2)`.

## 9. Notifications (`notify.py`)

Notifications fire on **state transitions only**, never on every Check:

| Event | Trigger |
|---|---|
| `drift_found` | Replica goes from no Drift to some Drift, or its Drift fingerprint changes |
| `drift_cleared` | Replica goes from some Drift to none |
| `instance_unreachable` | Instance goes from reachable to unreachable |
| `instance_recovered` | Instance goes from unreachable to reachable |
| `gravity_failed` | a gravity run fails or times out |
| `auto_reverted` | Auto-revert changed, skipped or stopped on something in this Check (one per Check) |

Each event can be switched off in config. A message names the Instance and summarises what happened, for example "pihole2: 3 Drift (2 Blocklists, 1 Domain rule)", and links to the UI when `public_url` is set. A notification that fails to send is logged and never fails the Check.

## 10. Auth and security (`auth.py`)

- **`auth: builtin`:**
  - The login form checks against `PLUMB_ADMIN_PASSWORD` using `hmac.compare_digest`.
  - The session cookie is `HttpOnly`, `SameSite=Strict`, and `Secure` when served over HTTPS.
  - A failed login waits 1 second before responding.
  - Every page except `/login` and static files requires a session.
- **`auth: none`:** no login. The actor is "anonymous". A warning is logged at startup.
- **CSRF in both modes:** every POST needs a token tied to the session, which htmx sends as a header.
- Never log or render app passwords, session IDs or `PLUMB_SECRET_KEY`.
- **Health endpoint:** `GET /healthz` returns 200 without auth (for Docker health checks) and reveals nothing.

## 11. UI

Server-rendered with Jinja2 and htmx. Plain, readable CSS with no framework requirement. Use semantic HTML: a real `<label>` for every checkbox and `<button>` for every action, and status shown as text as well as colour.

1. **Dashboard (`/`):**
   - A card for each Instance with its name, role (Primary/Replica), status (`ok`, `drift`, `unreachable`, `stale`, `rebuilding`), Drift count and last Check time.
   - A "Check now" button.
   - Each Replica card links to its Drift view.
2. **Drift view (`/replicas/{name}`):**
   - Drift grouped by Shared setting.
   - Each row shows the key, kind (missing/extra/changed), and Primary vs Replica values with the changed fields highlighted.
   - Each row has a checkbox, and each group has a "select all" control.
   - The buttons are **Revert selected** and **Promote selected**. Promote is disabled for Conflict rows, which are labelled "Conflict: revert only".
   - Results for each Item are shown inline after an action.
3. **History (`/history`):**
   - Newest first, paginated at 50.
   - Filters by Instance, action and Shared setting.
   - Each row shows the time, actor, action, Instance, Item, a before/after summary and ok/error, plus an **Undo** button (behind a confirmation).
4. **Login (`/login`):** only when `auth: builtin`.

## 12. Packaging

- **`Dockerfile`:**
  - Multi-stage build on `python:3.12-slim`.
  - Runs as a non-root user.
  - `EXPOSE 8080`, `HEALTHCHECK` against `/healthz`.
  - Volumes: `/config`, `/data` and the optional `/certs`.
  - In the container, `bind` defaults to `0.0.0.0` via an env override, and the README explains this.
- **`docker-compose.example.yml`:** a working example with an `.env` file for the secrets.
- **README:**
  - What it is, and how it differs from Nebula Sync.
  - Quick start.
  - Pi-hole setup: create an app password, and enable `app_sudo` if it's needed.
  - The config reference and the security notes.
  - Screenshots go under `docs/img/`, added later.

## 13. Tests

**Unit tests (`tests/unit`, no network):**
- normalisation and identity for every Shared setting, including mapping group IDs to names
- Drift classification: missing, extra, changed, and no Drift
- Conflict detection, including agreeing Replicas (no Conflict) and `None` as a state
- operation ordering (groups first, group deletes last)
- the Undo guard (refuses when the current state ≠ `after`)
- notification state transitions (fires once, and fires on clear and recover)
- config validation (each failure case in §3)
- the `PiholeClient` always logs out, even when a request raises (use `respx`)

**Integration test (`tests/integration`):**
- `docker-compose.yml` starts two `pihole/pihole` containers, with the image tag pinned to a specific v6 release.
- The admin password is set via `FTLCONF_webserver_api_password`.
- The test seeds the Primary with one of each Shared setting, plus a custom group.
- It creates Drift on the Replica, covering missing, extra and changed (including a group membership change).
- It runs a Check and asserts the expected Drift.
- It reverts everything and asserts that a new Check reports no Drift.
- It promotes one extra Item and asserts the Primary now has it.
- It undoes that Promote and asserts the Item has gone from the Primary.
- It asserts no sessions were leaked, using `GET /api/auth/sessions` on both containers.

**CI (`.github/workflows/ci.yml`):** `ruff check`, `ruff format --check`, unit tests, then the integration tests (Docker is available on `ubuntu-latest`).

## 14. Acceptance criteria (v0.1 is done when)

1. `docker compose up` with the example config, pointed at two real Pi-hole v6 Instances, shows the Dashboard after login.
2. A difference made by hand in a Replica's web UI shows up as Drift within one `check_interval_seconds`, and the configured Apprise target receives exactly one `drift_found`.
3. Reverting it from the Drift view clears it, without restarting DNS on either Pi-hole, and `drift_cleared` is sent.
4. Promoting an extra Item writes it to the Primary. The History entry's Undo removes it again.
5. Stopping a Replica sends `instance_unreachable` once. Starting it again sends `instance_recovered`.
6. A Conflict (two Replicas changed the same Item differently) can be reverted but not promoted, and the server rejects a forced POST.
7. No Pi-hole API sessions are left open after any Check or Apply.
8. CI passes.

## 15. Out of scope for v0.1

Auto-revert (since added in v0.2, §7.1), History retention, managing Instances in the UI, a settings page, two-way merging, tracking edits made directly on the Primary, Host settings, DHCP, AdGuard Home, and Teleporter.
