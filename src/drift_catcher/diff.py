"""Check logic: compare Replicas to Primary, detect Conflicts."""

import asyncio
import hashlib
from dataclasses import dataclass, field
from typing import Any

from .pihole import InstanceUnreachable, PiholeClient
from .items import (
    Item,
    create_item,
    get_blocklist_fields,
    get_cname_fields,
    get_client_fields,
    get_domain_rule_fields,
    get_group_fields,
    get_local_dns_fields,
    map_group_ids_to_names,
    normalize_blocklist,
    normalize_cname,
    normalize_client,
    normalize_domain_rule,
    normalize_group,
    normalize_local_dns,
)


@dataclass
class DriftEntry:
    """A single drift on one Item."""

    setting: str
    key: tuple[Any, ...]
    kind: str  # "missing", "extra", or "changed"
    primary_state: Item | None = None
    replica_state: Item | None = None


@dataclass
class CheckResult:
    """Result of a full check across all instances."""

    primary_name: str
    replicas: dict[str, tuple[bool, list[DriftEntry]]]  # name -> (reachable, drifts)
    stale: bool = False
    fingerprint: str | None = None


def classify_drift(
    primary_items: set[Item],
    replica_items: set[Item],
) -> list[DriftEntry]:
    """Classify drift between Primary and Replica items."""
    drifts = []

    # Find missing (on Primary, not on Replica)
    for item in primary_items:
        if item.key not in {i.key for i in replica_items}:
            drifts.append(DriftEntry(
                setting=item.setting,
                key=item.key,
                kind="missing",
                primary_state=item,
                replica_state=None,
            ))

    # Find extra (on Replica, not on Primary)
    for item in replica_items:
        if item.key not in {i.key for i in primary_items}:
            drifts.append(DriftEntry(
                setting=item.setting,
                key=item.key,
                kind="extra",
                primary_state=None,
                replica_state=item,
            ))

    # Find changed (on both, but different fields)
    for item in primary_items:
        if item.key in {i.key for i in replica_items}:
            replica_item = next(i for i in replica_items if i.key == item.key)
            if item.fields != replica_item.fields:
                drifts.append(DriftEntry(
                    setting=item.setting,
                    key=item.key,
                    kind="changed",
                    primary_state=item,
                    replica_state=replica_item,
                ))

    return sorted(drifts, key=lambda d: (d.setting, d.key))


def detect_conflicts(replica_drifts: list[list[DriftEntry]]) -> dict[str, list[DriftEntry]]:
    """Detect conflicts across multiple replicas.

    A conflict is when the same Item has drift on two or more Replicas with different replica_state values.
    None counts as a state. With one Replica, Conflicts never occur.
    """
    # Group by (setting, key)
    items_by_key: dict[tuple[str, tuple[Any, ...]], list[DriftEntry]] = {}

    for replica_name, drifts in replica_drifts:
        for drift in drifts:
            key = (drift.setting, drift.key)
            if key not in items_by_key:
                items_by_key[key] = []
            items_by_key[key].append(drift)

    # Find conflicts
    conflicts = {}
    for key, drifts in items_by_key.items():
        if len(drifts) < 2:
            continue

        # Extract replica_states (excluding None for missing/extra classification)
        states = [d.replica_state for d in drifts]

        # Check if all non-None states are the same
        non_none_states = [s for s in states if s is not None]
        has_conflict = len(non_none_states) > 1 and non_none_states[0] != non_none_states[-1]

        if has_conflict:
            conflicts[key] = drifts

    return conflicts


def compute_fingerprint(replica_drifts: list[list[DriftEntry]]) -> str:
    """Compute a fingerprint for the current drift state."""
    parts = []
    for name, drifts in sorted(replica_drifts):
        if not drifts:
            parts.append(f"{name}:ok")
        else:
            # Sort by (setting, key) and serialize
            sorted_drifts = sorted(drifts, key=lambda d: (d.setting, str(d.key)))
            drift_str = ",".join(
                f"{d.setting}:{str(d.key)}:{d.kind}" for d in sorted_drifts
            )
            parts.append(f"{name}:{drift_str}")

    content = "|".join(parts)
    return hashlib.sha256(content.encode()).hexdigest()[:16]


async def run_check(
    primary: PiholeClient,
    replicas: list[PiholeClient],
) -> CheckResult | None:
    """Run a full check comparing all instances.

    Returns None if Primary is unreachable.
    """
    # Try to read from Primary first
    try:
        async with primary as ph:
            pass  # Just test connectivity
    except InstanceUnreachable:
        return CheckResult(primary_name=primary.name, replicas={}, stale=True)

    # Read all items from Primary
    primary_items = await _read_all_items(primary)

    # Check each replica
    replica_results = {}
    for replica in replicas:
        try:
            async with replica as ph:
                pass  # Test connectivity
        except InstanceUnreachable:
            replica_results[replica.name] = (False, [])
            continue

        replica_items = await _read_all_items(replica)
        drifts = classify_drift(primary_items, replica_items)
        reachable = True
        replica_results[replica.name] = (reachable, drifts)

    # Compute fingerprint
    fingerprint = compute_fingerprint([(*v), for v in replica_results.values()]) if replica_results else None

    return CheckResult(
        primary_name=primary.name,
        replicas=replica_results,
        stale=False,
        fingerprint=fingerprint,
    )


async def _read_all_items(instance: PiholeClient) -> set[Item]:
    """Read all items from an instance."""
    items = set()

    # Blocklists
    blocklists = await instance.get_blocklists()
    for bl in blocklists:
        item = create_item("blocklists", bl, instance)
        items.add(item)

    # Domain rules
    domains = await instance.get_domain_rules()
    for dom in domains:
        item = create_item("domain_rules", dom, instance)
        items.add(item)

    # Groups
    groups = await instance.get_groups()
    for grp in groups:
        item = create_item("groups", grp, instance)
        items.add(item)

    # Clients
    clients = await instance.get_clients()
    for client in clients:
        item = create_item("clients", client, instance)
        items.add(item)

    # Local DNS
    dns_hosts = await instance.get_local_dns()
    for host in dns_hosts:
        item = create_item("local_dns", host, instance)
        items.add(item)

    # CNAMEs
    cnames = await instance.get_cnames()
    for cname in cnames:
        item = create_item("cnames", cname, instance)
        items.add(item)

    return items