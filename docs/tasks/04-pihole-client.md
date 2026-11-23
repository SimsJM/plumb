# Task 04: Pi-hole client

## Goal
An async client for one Instance: session login and logout, reading a `Snapshot`, and writing single Items (see INTERFACES.md → pihole.py).

## Files
- `src/drift_catcher/pihole.py`
- `tests/unit/test_pihole.py`
- Read only: `config.py`, `items.py`

## Sessions
- `__aenter__`:
  - `POST {url}/api/auth` with JSON `{"password": <password>}`. The response gives `session.sid`.
  - Send `X-FTL-SID: <sid>` on every later request.
  - When `session.valid` is false or the response is 401, raise `PiholeError("authentication failed")`.
- `__aexit__`: **always** `DELETE {url}/api/auth`, even when the body raised. Swallow and log errors from the logout itself.
- **Errors:** connection errors, timeouts (10s each) and 5xx responses raise `InstanceUnreachable`. Other 4xx responses raise `PiholeError` with the status code and the response's `error.message` if it has one.
- **TLS:** use `verify=cfg.ca_cert` if it's set, else `verify=cfg.verify_tls`.
- **`transport`:** when given, pass it to `httpx.AsyncClient` (tests use it).

## Endpoints

| Setting | Read | Create | Update | Delete |
|---|---|---|---|---|
| GROUPS | `GET /api/groups` → `groups` | `POST /api/groups` | `PUT /api/groups/{name}` | `DELETE /api/groups/{name}` |
| BLOCKLISTS | `GET /api/lists` → `lists` | `POST /api/lists?type={type}` | `PUT /api/lists/{address}?type={type}` | `DELETE /api/lists/{address}?type={type}` |
| DOMAINS | `GET /api/domains` → `domains` | `POST /api/domains/{type}/{kind}` | `PUT /api/domains/{type}/{kind}/{domain}` | `DELETE /api/domains/{type}/{kind}/{domain}` |
| CLIENTS | `GET /api/clients` → `clients` | `POST /api/clients` | `PUT /api/clients/{client}` | `DELETE /api/clients/{client}` |
| LOCAL_DNS | `GET /api/config/dns/hosts` → `config.dns.hosts` | `PUT /api/config/dns/hosts/{value}` | delete then create | `DELETE /api/config/dns/hosts/{value}` |
| CNAMES | `GET /api/config/dns/cnameRecords` → `config.dns.cnameRecords` | `PUT /api/config/dns/cnameRecords/{value}` | delete old then create | `DELETE /api/config/dns/cnameRecords/{value}` |

- **Encoding:** URL-encode every path segment with `urllib.parse.quote(s, safe="")`, because regexes and URLs contain `/`, `?`, `^` and similar.
- **Request bodies:** create and update bodies come from `items.to_payload(item, await self.group_ids())`.
  - For BLOCKLISTS, the create body also includes `"address"`.
  - For DOMAINS, the create body includes `"domain"`.
  - For GROUPS, the create body includes `"name"`.
  - For CLIENTS, the create body includes `"client"`.
- **Updating LOCAL_DNS and CNAMES:** these have no update endpoint. For CNAMES, look up the current entry for that domain (re-read the list), delete it, then create the new one.
- **`snapshot()`:** read GROUPS first, to build the `id → name` map. Then read the other five and `normalise` each. Return all six Settings.
- **`run_gravity()`:** `POST /api/action/gravity`, then read the streamed body until it ends (timeout = `timeout`). A non-2xx status, a timeout, or a body containing `"[✗]"` or `"Error"` on its last lines raises `PiholeError`.
- **Group 0:** `delete()` on GROUPS with the name `"Default"` must raise `PiholeError("the Default group cannot be deleted")` without making any request.

> The paths and payloads come from the Pi-hole v6 docs as best known. Task 15 verifies them against real containers. If you know a path is different, follow the real API and note it in `docs/API-NOTES.md`.

## Tests (using `respx`)
- Login sends the password, and the SID header goes on later calls.
- **Logout happens even when a request inside the `async with` block raises.** This test matters most.
- A 401 on login raises `PiholeError`. A connection error raises `InstanceUnreachable`. A 503 raises `InstanceUnreachable`.
- `snapshot()` returns all six Settings, with group names resolved.
- `create`, `update` and `delete` hit the right method, path and encoding for one Item of each Setting. Use a regex domain like `(^|\.)ads\.example\.com$`.
- Deleting the Default group makes no request.
- `run_gravity` success and failure.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
