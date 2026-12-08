"""Compare each Replica with the Primary to find Drift, and mark Conflicts. Pure functions."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal

from .items import Item, Key, Setting, Snapshot, item_to_json


class DriftKind(StrEnum):
    MISSING = "missing"
    EXTRA = "extra"
    CHANGED = "changed"


DRIFT_KIND_LABELS = {
    DriftKind.MISSING: "Missing",
    DriftKind.EXTRA: "Extra",
    DriftKind.CHANGED: "Different",
}


@dataclass(frozen=True)
class Drift:
    replica: str
    setting: Setting
    key: Key
    kind: DriftKind
    primary_state: Item | None
    replica_state: Item | None
    conflict: bool = False

    def same_as(self, other: Drift | None) -> bool:
        """Whether two Drift entries describe the same difference (ignores the conflict flag)."""
        return other is not None and (self.kind, self.primary_state, self.replica_state) == (
            other.kind,
            other.primary_state,
            other.replica_state,
        )


Status = Literal["ok", "drift", "unreachable", "login_failed", "stale", "rebuilding"]
DOWN = ("unreachable", "login_failed")  # no snapshot this Check: Drift unknown


@dataclass
class CheckResult:
    at: datetime
    primary_reachable: bool
    statuses: dict[str, Status]
    drift: dict[str, list[Drift]]


def drift_id(setting: Setting, key: Key) -> str:
    """Stable text id for one Item's Drift, used by the UI's checkboxes and the MCP tools."""
    return f"{setting.value}|{json.dumps(list(key))}"


def parse_drift_id(value: str) -> tuple[Setting, Key]:
    """Inverse of drift_id. Raises ValueError on anything malformed."""
    setting, _, key = value.partition("|")
    parsed = json.loads(key) if key else None
    if not isinstance(parsed, list) or not all(isinstance(k, str) for k in parsed):
        raise ValueError(f"not a Drift id: {value!r}")
    return Setting(setting), tuple(parsed)


def compare(primary: Snapshot, replica_name: str, replica: Snapshot) -> list[Drift]:
    out: list[Drift] = []
    for setting in Setting:
        p_items = primary.get(setting, {})
        r_items = replica.get(setting, {})
        for key in sorted(p_items.keys() | r_items.keys()):
            p, r = p_items.get(key), r_items.get(key)
            if r is None:
                kind = DriftKind.MISSING
            elif p is None:
                kind = DriftKind.EXTRA
            elif p.fields != r.fields:
                kind = DriftKind.CHANGED
            else:
                continue
            out.append(Drift(replica_name, setting, key, kind, p, r))
    return out


def mark_conflicts(drift: dict[str, list[Drift]]) -> dict[str, list[Drift]]:
    states: dict[tuple[Setting, Key], list[str | None]] = defaultdict(list)
    for entries in drift.values():
        for d in entries:
            states[(d.setting, d.key)].append(item_to_json(d.replica_state))
    conflicted = {k for k, v in states.items() if len(v) > 1 and len(set(v)) > 1}
    return {
        name: [dataclasses.replace(d, conflict=(d.setting, d.key) in conflicted) for d in entries]
        for name, entries in drift.items()
    }


def fingerprint(drift: list[Drift]) -> str:
    if not drift:
        return ""
    rows = sorted(
        [
            d.setting.value,
            list(d.key),
            d.kind.value,
            item_to_json(d.primary_state),
            item_to_json(d.replica_state),
        ]
        for d in drift
    )
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
