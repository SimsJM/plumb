"""Item model, identity keys, and normalisation per Shared setting."""

from typing import Any

from .pihole import PiholeClient


# Group ID to name mapping (Default = 0)
DEFAULT_GROUP_ID = "Default"


def get_group_names(instance: PiholeClient) -> dict[int, str]:
    """Get group ID to name mapping for an instance."""
    groups = await instance.get_groups()
    return {g["id"]: g["name"] for g in groups}


def map_group_ids_to_names(group_ids: list[int], instance: PiholeClient) -> list[str]:
    """Convert group IDs to sorted list of names."""
    id_to_name = get_group_names(instance)
    # Group ID 0 (Default) always exists and must never be deleted
    result = []
    for gid in sorted(group_ids):
        if gid == 0:
            continue  # Skip Default group - it's implicit
        name = id_to_name.get(gid, f"Unknown_{gid}")
        result.append(name)
    return sorted(result)


def map_group_names_to_ids(group_names: list[str], instance: PiholeClient) -> list[int]:
    """Convert group names to IDs for an instance."""
    name_to_id = {g["name"]: g["id"] for g in await instance.get_groups()}
    result = []
    for name in group_names:
        if name == DEFAULT_GROUP_ID:
            continue  # Default is implicit, don't include it
        gid = name_to_id.get(name)
        if gid is not None and gid != 0:
            result.append(gid)
    return sorted(result)


# =============================================================================
# Blocklists
# =============================================================================

def normalize_blocklist(item: dict[str, Any]) -> tuple[str, str]:
    """Normalize blocklist item to identity key."""
    address = item.get("address", "")
    blocktype = item.get("type", "block")
    return (address, blocktype)


def get_blocklist_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Extract comparable fields from a blocklist item."""
    return {
        "enabled": item.get("enabled"),
        "comment": item.get("comment", ""),
        "groups": item.get("groups", []),
    }


# =============================================================================
# Domain rules
# =============================================================================

def normalize_domain_rule(item: dict[str, Any]) -> tuple[str, str, str]:
    """Normalize domain rule to identity key."""
    domain = item.get("domain", "")
    type_ = item.get("type", "regex")
    kind = item.get("kind", "block")
    return (domain, type_, kind)


def get_domain_rule_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Extract comparable fields from a domain rule item."""
    return {
        "enabled": item.get("enabled"),
        "comment": item.get("comment", ""),
        "groups": item.get("groups", []),
    }


# =============================================================================
# Groups
# =============================================================================

def normalize_group(item: dict[str, Any]) -> tuple[str,]:
    """Normalize group to identity key (name only)."""
    return (item.get("name", ""),)


def get_group_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Extract comparable fields from a group item."""
    return {
        "enabled": item.get("enabled"),
        "comment": item.get("comment", ""),
    }


# =============================================================================
# Clients
# =============================================================================

def normalize_client(item: dict[str, Any]) -> tuple[str,]:
    """Normalize client to identity key (client string only)."""
    return (item.get("client", ""),)


def get_client_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Extract comparable fields from a client item."""
    return {
        "comment": item.get("comment", ""),
        "groups": item.get("groups", []),
    }


# =============================================================================
# Local DNS (hosts)
# =============================================================================

def normalize_local_dns(item: str) -> tuple[str, str]:
    """Normalize local DNS entry to identity key."""
    # Format is "IP HOSTNAME"
    parts = item.split(" ", 1)
    ip = parts[0] if len(parts) > 0 else ""
    hostname = parts[1] if len(parts) > 1 else ""
    return (ip, hostname)


def get_local_dns_fields(item: str) -> dict[str, Any]:
    """Local DNS has no comparable fields - just the value itself."""
    return {}


# =============================================================================
# CNAMEs
# =============================================================================

def normalize_cname(item: str) -> tuple[str,]:
    """Normalize CNAME to identity key (domain only)."""
    # Format is "domain,target[,ttl]"
    parts = item.split(",", 1)
    domain = parts[0] if len(parts) > 0 else ""
    return (domain,)


def get_cname_fields(item: str) -> dict[str, Any]:
    """Extract comparable fields from a CNAME item."""
    # Format is "domain,target[,ttl]"
    parts = item.split(",", 2)
    domain = parts[0] if len(parts) > 0 else ""
    target = parts[1] if len(parts) > 1 else ""
    ttl = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
    return {
        "target": target,
        "ttl": ttl,
    }


# =============================================================================
# Item class - unified interface
# =============================================================================

class Item:
    """Unified item representation for comparison."""

    def __init__(self, setting: str, key: tuple[Any, ...], fields: dict[str, Any]):
        self.setting = setting
        self.key = key
        self.fields = fields

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Item):
            return False
        return (
            self.setting == other.setting
            and self.key == other.key
            and self.fields == other.fields
        )

    def __hash__(self) -> int:
        return hash((self.setting, self.key, tuple(sorted(self.fields.items()))) or None)

    def __repr__(self) -> str:
        return f"Item(setting={self.setting!r}, key={self.key!r}, fields={self.fields})"


def create_item(
    setting: str,
    item_data: dict[str, Any] | str,  # Can be dict or string (for Local DNS/CNAMEs)
    instance: PiholeClient | None = None,
) -> Item:
    """Create a normalized Item from raw Pi-hole data."""
    if setting == "blocklists":
        key = normalize_blocklist(item_data)
        fields = get_blocklist_fields(item_data)
    elif setting == "domain_rules":
        key = normalize_domain_rule(item_data)
        fields = get_domain_rule_fields(item_data)
    elif setting == "groups":
        if isinstance(item_data, dict):
            key = normalize_group(item_data)
            fields = get_group_fields(item_data)
        else:
            raise ValueError(f"Groups must be a dict, got {type(item_data)}")
    elif setting == "clients":
        key = normalize_client(item_data)
        fields = get_client_fields(item_data)
    elif setting == "local_dns":
        if isinstance(item_data, str):
            key = normalize_local_dns(item_data)
            fields = get_local_dns_fields(item_data)
        else:
            raise ValueError(f"Local DNS must be a string, got {type(item_data)}")
    elif setting == "cnames":
        if isinstance(item_data, str):
            key = normalize_cname(item_data)
            fields = get_cname_fields(item_data)
        else:
            raise ValueError(f"CNAMEs must be a string, got {type(item_data)}")
    else:
        raise ValueError(f"Unknown setting: {setting}")

    return Item(setting=setting, key=key, fields=fields)


def items_equal(a: Item, b: Item) -> bool:
    """Check if two Items are equal (same identity and same fields)."""
    return a == b


def items_different(a: Item, b: Item) -> dict[str, Any]:
    """Get the differences between two Items."""
    diff = {}
    all_keys = set(a.fields.keys()) | set(b.fields.keys())
    for key in all_keys:
        val_a = a.fields.get(key)
        val_b = b.fields.get(key)
        if val_a != val_b:
            diff[key] = {"a": val_a, "b": val_b}
    return diff