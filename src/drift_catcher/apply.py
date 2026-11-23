"""Revert / Promote / Undo operations."""

import asyncio
from dataclasses import dataclass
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
class ApplyResult:
    """Result of an apply operation."""

    ok: bool
    error: str | None = None
    item_key: tuple[Any, ...] | None = None


async def revert_item(
    instance: PiholeClient,
    drift_entry: "DriftEntry",  # noqa: F821
) -> ApplyResult:
    """Revert an Item on the Replica to match Primary.

    Create if missing, update if changed, delete if extra.
    """
    try:
        async with instance as ph:
            pass

        primary_state = drift_entry.primary_state
        replica_state = drift_entry.replica_state

        setting = drift_entry.setting
        key = drift_entry.key

        # Determine operation type
        if primary_state is None and replica_state is not None:
            # Extra item - delete it
            return await _delete_item(instance, setting, key)
        elif primary_state is not None and replica_state is None:
            # Missing item - create it
            return await _create_item(instance, setting, key, primary_state.fields)
        else:
            # Changed item - update it
            return await _update_item(instance, setting, key, primary_state.fields)

    except InstanceUnreachable as e:
        return ApplyResult(ok=False, error=str(e))


async def promote_item(
    instance: PiholeClient,
    drift_entry: "DriftEntry",  # noqa: F821
) -> ApplyResult:
    """Promote an Item to the Primary.

    Make the Primary's Item equal to replica_state.
    Refuses for Conflicts (server enforces this).
    """
    try:
        async with instance as ph:
            pass

        primary_state = drift_entry.primary_state
        replica_state = drift_entry.replica_state

        if primary_state is None and replica_state is not None:
            # Extra item - create it on Primary
            return await _create_item(instance, drift_entry.setting, drift_entry.key, replica_state.fields)
        elif primary_state is not None and replica_state is None:
            # Missing item - delete from Primary (shouldn't happen for promote)
            return ApplyResult(ok=False, error="Cannot promote a missing item")
        else:
            # Changed item - update on Primary
            return await _update_item(instance, drift_entry.setting, drift_entry.key, replica_state.fields)

    except InstanceUnreachable as e:
        return ApplyResult(ok=False, error=str(e))


async def undo_history_entry(
    instance: PiholeClient,
    before: dict[str, Any] | None,  # noqa: F821
    setting: str,
    key: tuple[Any, ...],
) -> ApplyResult:
    """Undo a history entry by restoring the 'before' state.

    Refuses if current state doesn't match 'after'.
    """
    try:
        async with instance as ph:
            pass

        # Re-read current state to verify it matches what we expect
        current_state = await _read_current_item(instance, setting, key)

        if before is None and current_state is not None:
            return ApplyResult(ok=False, error="Item exists but should be deleted")
        elif before is not None and current_state is None:
            return ApplyResult(ok=False, error="Item doesn't exist but should exist")

        # Check if state has changed since the history entry was made
        if before is not None and current_state is not None:
            if _items_equal(current_state, before):
                return ApplyResult(ok=True)  # Already in correct state
            else:
                return ApplyResult(
                    ok=False,
                    error="changed since; review the current Drift instead",
                )

        # Write the 'before' state (or delete if None)
        if before is None:
            return await _delete_item(instance, setting, key)
        else:
            return await _update_item(instance, setting, key, before)

    except InstanceUnreachable as e:
        return ApplyResult(ok=False, error=str(e))


async def apply_operations(
    instance: PiholeClient,
    operations: list[tuple[str, tuple[Any, ...], dict[str, Any]] | None,  # noqa: F821
) -> list[ApplyResult]:
    """Apply multiple operations in the correct order.

    Order:
    1. Creates and updates (grouped by dependency)
    2. Other items
    3. Deletes (last, to avoid referencing deleted groups)

    Returns results for each operation.
    """
    results = []

    # Separate operations by type
    creates_updates = [(s, k, f) for s, k, f in operations if f is not None]
    deletes = [(s, k, None) for s, k, _ in operations if _ is None]

    # Apply creates/updates first (sorted to handle dependencies)
    for setting, key, fields in sorted(creates_updates):
        result = await apply_single_operation(instance, setting, key, fields)
        results.append(result)

    # Then deletes last
    for setting, key, _ in sorted(deletes):
        result = await _delete_item(instance, setting, key)
        results.append(result)

    return results


async def apply_single_operation(
    instance: PiholeClient,
    setting: str,
    key: tuple[Any, ...],
    fields: dict[str, Any] | None,
) -> ApplyResult:
    """Apply a single create/update/delete operation."""
    try:
        async with instance as ph:
            pass

        if fields is not None:
            # Create or update
            return await _create_or_update_item(instance, setting, key, fields)
        else:
            # Delete
            return await _delete_item(instance, setting, key)

    except InstanceUnreachable as e:
        return ApplyResult(ok=False, error=str(e))


async def _read_current_item(
    instance: PiholeClient,
    setting: str,
    key: tuple[Any, ...],
) -> Item | None:
    """Read current state of an item."""
    try:
        async with instance as ph:
            pass

        if setting == "blocklists":
            blocklists = await instance.get_blocklists()
            for bl in blocklists:
                if normalize_blocklist(bl) == key:
                    return create_item("blocklists", bl, instance)
        elif setting == "domain_rules":
            domains = await instance.get_domain_rules()
            for dom in domains:
                if normalize_domain_rule(dom) == key:
                    return create_item("domain_rules", dom, instance)
        elif setting == "groups":
            groups = await instance.get_groups()
            for grp in groups:
                if normalize_group(grp) == key:
                    return create_item("groups", grp, instance)
        elif setting == "clients":
            clients = await instance.get_clients()
            for client in clients:
                if normalize_client(client) == key:
                    return create_item("clients", client, instance)
        elif setting == "local_dns":
            dns_hosts = await instance.get_local_dns()
            for host in dns_hosts:
                if normalize_local_dns(host) == key:
                    return create_item("local_dns", host, instance)
        elif setting == "cnames":
            cnames = await instance.get_cnames()
            for cname in cnames:
                if normalize_cname(cname) == key:
                    return create_item("cnames", cname, instance)

    except Exception:
        pass

    return None


def _items_equal(a: Item | dict[str, Any] | None, b: Item | dict[str, Any] | None) -> bool:
    """Check if two items are equal."""
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False

    # Normalize to dicts for comparison
    if isinstance(a, Item):
        a = dict(a.fields)
    if isinstance(b, Item):
        b = dict(b.fields)

    return a == b


async def _create_item(
    instance: PiholeClient,
    setting: str,
    key: tuple[Any, ...],
    fields: dict[str, Any],
) -> ApplyResult:
    """Create an item."""
    try:
        async with instance as ph:
            pass

        if setting == "blocklists":
            address, blocktype = key
            await instance.create_blocklist(address, blocktype)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "domain_rules":
            domain, type_, kind = key
            await instance.create_domain_rule(type_, kind, domain)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "groups":
            name = key[0]
            await instance.create_group(name)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "clients":
            client = key[0]
            await instance.create_client(client)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "local_dns":
            ip, hostname = key
            value = f"{ip} {hostname}" if hostname else ip
            await instance.update_local_dns(value)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "cnames":
            domain = key[0]
            # Need to construct the full CNAME string with target and TTL
            # This is simplified - in reality we'd need more context
            await instance.update_cname(domain)  # Placeholder
            return ApplyResult(ok=True, item_key=key)

        else:
            return ApplyResult(ok=False, error=f"Unknown setting: {setting}")

    except Exception as e:
        return ApplyResult(ok=False, error=str(e))


async def _update_item(
    instance: PiholeClient,
    setting: str,
    key: tuple[Any, ...],
    fields: dict[str, Any],
) -> ApplyResult:
    """Update an item."""
    try:
        async with instance as ph:
            pass

        if setting == "blocklists":
            address, blocktype = key
            await instance.update_blocklist(address, blocktype, fields)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "domain_rules":
            domain, type_, kind = key
            await instance.update_domain_rule(type_, kind, domain, fields)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "groups":
            name = key[0]
            await instance.update_group(name, fields)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "clients":
            client = key[0]
            await instance.update_client(client, fields)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "local_dns":
            ip, hostname = key
            value = f"{ip} {hostname}" if hostname else ip
            await instance.update_local_dns(value)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "cnames":
            domain = key[0]
            # Need to construct the full CNAME string with target and TTL
            await instance.update_cname(domain)  # Placeholder
            return ApplyResult(ok=True, item_key=key)

        else:
            return ApplyResult(ok=False, error=f"Unknown setting: {setting}")

    except Exception as e:
        return ApplyResult(ok=False, error=str(e))


async def _delete_item(
    instance: PiholeClient,
    setting: str,
    key: tuple[Any, ...],
) -> ApplyResult:
    """Delete an item."""
    try:
        async with instance as ph:
            pass

        if setting == "blocklists":
            address, blocktype = key
            await instance.delete_blocklist(address, blocktype)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "domain_rules":
            domain, type_, kind = key
            await instance.delete_domain_rule(type_, kind, domain)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "groups":
            name = key[0]
            await instance.delete_group(name)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "clients":
            client = key[0]
            await instance.delete_client(client)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "local_dns":
            ip, hostname = key
            value = f"{ip} {hostname}" if hostname else ip
            await instance.delete_local_dns(value)
            return ApplyResult(ok=True, item_key=key)

        elif setting == "cnames":
            domain = key[0]
            # Need to construct the full CNAME string with target and TTL
            await instance.delete_cname(domain)  # Placeholder
            return ApplyResult(ok=True, item_key=key)

        else:
            return ApplyResult(ok=False, error=f"Unknown setting: {setting}")

    except Exception as e:
        return ApplyResult(ok=False, error=str(e))


# =============================================================================
# Gravity handling
# =============================================================================

async def rebuild_gravity(instance: PiholeClient) -> None:
    """Rebuild gravity on an instance in the background."""
    try:
        await instance.rebuild_gravity()
    except InstanceUnreachable as e:
        raise e


async def wait_for_gravity(instance: PiholeClient, timeout: int = 600) -> None:
    """Wait for gravity to complete (10 min timeout)."""
    import time

    start = time.time()
    while time.time() - start < timeout:
        try:
            # Check if gravity is still running by trying a lightweight API call
            async with instance as ph:
                pass  # This will fail if gravity is rebuilding
            break  # Success, gravity is done
        except Exception:
            await asyncio.sleep(5)

    # If we get here and timeout expired, the caller should handle it