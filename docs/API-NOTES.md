# Pi-hole API notes

Where the real Pi-hole v6 API differs from what `docs/tasks/04-pihole-client.md` assumed, and anything else that's surprising. `tests/integration` runs against real containers and confirms these.

## Not yet verified against a live Pi-hole

The integration tests haven't run yet, because Docker wasn't available on the machine Plumb was built on. They run in CI (the `integration` job). Until they pass there, treat these as unconfirmed:

- the request body field names for creating lists, domains, groups and clients
- `PUT /api/config/dns/hosts/{value}` and `cnameRecords/{value}` adding an entry, and `DELETE` removing it
- the gravity stream's failure marker (`[✗]`)
- groups using `comment`, not v5's `description`
- whether `webserver.api.app_sudo` is needed for config writes with an app password, and whether `/api/auth` says `app-password correct` for one (`tests/integration/test_app_sudo.py`, task 32)
- the meaning of `/api/lists` `status` codes 1–4 used by `blocklist_health` (task 43)

## Known behaviour

- **CNAME records** are stored as the string `domain,target[,ttl]`, and that whole string is their identity in the API. So Plumb updates one by deleting the stored record and creating the new one.
- **Local DNS records** have no fields beyond their identity (IP + hostname), so they can only be Missing or Extra, never Different.
