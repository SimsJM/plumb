# Task 03: Items and identity

## Goal
Turn raw Pi-hole API data into normalised `Item`s that can be compared across Instances (see INTERFACES.md → items.py). Pure functions only, with no network.

## Files
- `src/drift_catcher/items.py`
- `tests/unit/test_items.py`
- `tests/unit/fixtures/` (JSON samples of raw API data you write by hand)

## Raw input shapes (Pi-hole v6)
- **BLOCKLISTS:** objects `{"address", "type": "block"|"allow", "enabled", "comment", "groups": [int], "id", ...}`
- **DOMAINS:** objects `{"domain", "type": "allow"|"deny", "kind": "exact"|"regex", "enabled", "comment", "groups": [int], "id", ...}`
- **GROUPS:** objects `{"name", "enabled", "comment", "id", ...}`
- **CLIENTS:** objects `{"client", "comment", "groups": [int], "id", ...}`
- **LOCAL_DNS:** strings `"192.168.1.10 nas.lan"` (IP, whitespace, hostname)
- **CNAMES:** strings `"alias.lan,target.lan"` or `"alias.lan,target.lan,300"`

## Identity and compared fields

| Setting | Key | fields |
|---|---|---|
| BLOCKLISTS | (address, type) | enabled, comment, groups |
| DOMAINS | (domain, type, kind) | enabled, comment, groups |
| GROUPS | (name,) | enabled, comment |
| CLIENTS | (client,) | comment, groups |
| LOCAL_DNS | (ip, hostname) | none (`{}`) |
| CNAMES | (domain,) | target, ttl (`int` or `None`) |

## Rules
- **Ignored fields:** drop everything not in the table (`id`, `date_added`, `date_modified`, `unicode`, counters, ...).
- **Groups:** convert `groups` from IDs to a **sorted list of names** using `group_names`. An ID with no name becomes `"#<id>"`, so the difference stays visible.
- **Comments:** `None` and `""` both become `""`.
- **Strings:** trim whitespace in LOCAL_DNS and CNAME entries. Lower-case hostnames and domains in LOCAL_DNS and CNAMES only (they're DNS names). Never change the case of DOMAINS, because regexes are case-sensitive.
- **`to_payload(item, group_ids)`:** builds the JSON body Pi-hole expects for a create or update, mapping group names back to IDs. For LOCAL_DNS and CNAMES, return `{"value": "<ip hostname>"}` or `{"value": "<domain,target[,ttl]>"}`. A group name missing from `group_ids` raises `KeyError`.
- **JSON round-trip:** `item_to_json` / `item_from_json` must round-trip exactly (tuples survive) and map `None` to `None`.

## Tests
- `normalise` for each Setting from fixtures.
- Group ID → name mapping, including an unknown ID.
- Comment normalisation.
- Two raw Items that differ only in ignored fields normalise equal.
- `to_payload` maps names → IDs, and raises on an unknown group.
- JSON round-trip for one Item of each Setting.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
