"""Normalise raw Pi-hole API data into Items that can be compared across Instances."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Setting(StrEnum):
    BLOCKLISTS = "blocklists"
    DOMAINS = "domains"
    GROUPS = "groups"
    CLIENTS = "clients"
    LOCAL_DNS = "local_dns"
    CNAMES = "cnames"


Key = tuple[str, ...]


@dataclass(frozen=True)
class Item:
    setting: Setting
    key: Key
    fields: dict[str, Any]


Snapshot = dict[Setting, dict[Key, Item]]

SETTING_LABELS = {
    Setting.BLOCKLISTS: "Blocklists",
    Setting.DOMAINS: "Domain rules",
    Setting.GROUPS: "Groups",
    Setting.CLIENTS: "Clients",
    Setting.LOCAL_DNS: "Local DNS records",
    Setting.CNAMES: "CNAME records",
}


def identity(setting: Setting, key: Key) -> str:
    """A short readable name for an Item, for tables and agent output."""
    match setting:
        case Setting.BLOCKLISTS:
            return f"{key[0]} · {key[1]}"
        case Setting.DOMAINS:
            return f"{key[0]} · {key[1]} {key[2]}"
        case Setting.LOCAL_DNS:
            return f"{key[1]} → {key[0]}"
        case _:
            return key[0] if key else ""


def empty_snapshot() -> Snapshot:
    return {s: {} for s in Setting}


def _comment(value: Any) -> str:
    return value or ""


def _group_names(ids: list[int], group_names: dict[int, str]) -> list[str]:
    return sorted(group_names.get(i, f"#{i}") for i in ids or [])


def _parse_cname(raw: str) -> tuple[str, str, int | None]:
    parts = [p.strip() for p in raw.split(",")]
    ttl = int(parts[2]) if len(parts) > 2 and parts[2] else None
    return parts[0].lower(), parts[1].lower(), ttl


def _one(setting: Setting, raw: Any, group_names: dict[int, str]) -> Item:
    match setting:
        case Setting.BLOCKLISTS:
            key = (raw["address"], raw["type"])
            fields = {
                "enabled": bool(raw.get("enabled", True)),
                "comment": _comment(raw.get("comment")),
                "groups": _group_names(raw.get("groups", []), group_names),
            }
        case Setting.DOMAINS:
            key = (raw["domain"], raw["type"], raw["kind"])
            fields = {
                "enabled": bool(raw.get("enabled", True)),
                "comment": _comment(raw.get("comment")),
                "groups": _group_names(raw.get("groups", []), group_names),
            }
        case Setting.GROUPS:
            key = (raw["name"],)
            fields = {
                "enabled": bool(raw.get("enabled", True)),
                "comment": _comment(raw.get("comment")),
            }
        case Setting.CLIENTS:
            key = (raw["client"],)
            fields = {
                "comment": _comment(raw.get("comment")),
                "groups": _group_names(raw.get("groups", []), group_names),
            }
        case Setting.LOCAL_DNS:
            ip, hostname = raw.split(None, 1)
            key = (ip.strip(), hostname.strip().lower())
            fields = {}
        case Setting.CNAMES:
            domain, target, ttl = _parse_cname(raw)
            key = (domain,)
            fields = {"target": target, "ttl": ttl}
    return Item(setting, key, fields)


def normalise(setting: Setting, raw: list[Any], group_names: dict[int, str]) -> dict[Key, Item]:
    items = (_one(setting, r, group_names) for r in raw if r)
    return {item.key: item for item in items}


def dns_value(item: Item) -> str:
    """The single string Pi-hole uses as the identity of a Local DNS or CNAME record."""
    if item.setting is Setting.LOCAL_DNS:
        return f"{item.key[0]} {item.key[1]}"
    value = f"{item.key[0]},{item.fields['target']}"
    if item.fields.get("ttl") is not None:
        value += f",{item.fields['ttl']}"
    return value


def to_payload(item: Item, group_ids: dict[str, int]) -> dict[str, Any]:
    if item.setting in (Setting.LOCAL_DNS, Setting.CNAMES):
        return {"value": dns_value(item)}
    payload = dict(item.fields)
    if "groups" in payload:
        payload["groups"] = [group_ids[name] for name in payload["groups"]]
    return payload


def item_to_json(item: Item | None) -> str | None:
    if item is None:
        return None
    return json.dumps(
        {"setting": item.setting.value, "key": list(item.key), "fields": item.fields},
        sort_keys=True,
    )


def item_from_json(data: str | None) -> Item | None:
    if data is None:
        return None
    raw = json.loads(data)
    return Item(Setting(raw["setting"]), tuple(raw["key"]), raw["fields"])
