# Task 09: Notifications

## Goal
Send a notification only when an Instance's state **changes**, never on every Check. Delivery goes through Apprise. See INTERFACES.md → notify.py.

## Files
- `src/drift_catcher/notify.py`
- `tests/unit/test_notify.py`
- Read only: `config.py`, `history.py` (`InstanceState`), `diff.py`

## `transitions(prev, new) -> list[Event]`
"Reachable" means any status other than `unreachable`. `prev=None` (first Check ever) counts as reachable with no Drift.

| Change | Events |
|---|---|
| reachable → unreachable | `instance_unreachable` |
| unreachable → reachable | `instance_recovered`, plus the Drift events below compared with the last *reachable* fingerprint (use `new` against `""` if it's unknown) |
| fingerprint `""` → non-empty | `drift_found` |
| non-empty → a different non-empty | `drift_found` |
| non-empty → `""` | `drift_cleared` |
| unchanged | nothing |

`stale` (for the Primary) and `rebuilding` never trigger events on their own. Treat `stale` as "keep the previous state": no events.

## `Notifier`
- `send` defaults to an `apprise.Apprise` object, built once with every URL in `cfg.urls`, calling `notify(title=..., body=...)`.
- `emit(event, instance, body)` does nothing if `cfg.events.<event>` is false or `cfg.urls` is empty.
- **Title format:** `"Drift Catcher: <instance> <event in words>"`, for example `"Drift Catcher: pihole2 drift found"`.
- If `public_url` is set, add a final line `<public_url>/replicas/<instance>` for Drift events, and `<public_url>/` for others.
- `emit` **never raises**: catch everything, log it, and continue.
- Add a helper `drift_summary(drift: list[Drift]) -> str`, for example `"3 Drift (2 blocklists, 1 domains)"`. It counts by Setting, in enum order.

## Tests
- Every row of the transitions table, including `prev=None`, recovery that comes with new Drift, and `stale`.
- `emit` respects each event toggle, and does nothing with no URLs.
- `emit` swallows an exception raised by `send`.
- The link is added only when `public_url` is set.
- `drift_summary` output.

Inject a fake `send` that records calls. Never call the real Apprise in tests.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
