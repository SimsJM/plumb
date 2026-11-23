"""History: SQLite schema + queries."""

import sqlite3
from datetime import datetime, timezone
from typing import Any


def get_db_path(config) -> str:  # noqa: F821
    """Get database path from config."""
    return config.database.path  # type: ignore


def init_database(db_path: str) -> None:
    """Initialize the SQLite database with schema."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS history (
            id          INTEGER PRIMARY KEY,
            at          TEXT NOT NULL,
            actor       TEXT NOT NULL,
            action      TEXT NOT NULL,
            instance    TEXT NOT NULL,
            setting     TEXT NOT NULL,
            item_key    TEXT NOT NULL,
            before      TEXT,
            after       TEXT,
            undo_of     INTEGER REFERENCES history(id),
            ok          INTEGER NOT NULL,
            error       TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS instance_state (
            name             TEXT PRIMARY KEY,
            status           TEXT NOT NULL,
            drift_fingerprint TEXT,
            last_check_at    TEXT
        )
    """)

    conn.commit()
    conn.close()


def insert_history_entry(
    actor: str,
    action: str,
    instance: str,
    setting: str,
    item_key: tuple[Any, ...],
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    undo_of: int | None = None,
    ok: bool = True,
    error: str | None = None,
) -> int:
    """Insert a history entry. Returns the ID."""
    conn = sqlite3.connect(get_db_path())  # type: ignore
    cursor = conn.cursor()

    at = datetime.now(timezone.utc).isoformat()
    item_key_json = _serialize_item_key(item_key)
    before_json = _serialize_dict(before) if before else None
    after_json = _serialize_dict(after) if after is not None else None

    cursor.execute(
        """
        INSERT INTO history (at, actor, action, instance, setting, item_key, before, after, undo_of, ok, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (at, actor, action, instance, setting, item_key_json, before_json, after_json, undo_of, 1 if ok else 0, error),
    )

    conn.commit()
    result = cursor.lastrowid
    conn.close()

    return result


def get_history_entries(
    limit: int = 50,
    offset: int = 0,
    instance_filter: str | None = None,
    action_filter: str | None = None,
    setting_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Get history entries with optional filters."""
    conn = sqlite3.connect(get_db_path())  # type: ignore
    cursor = conn.cursor()

    query = "SELECT * FROM history WHERE 1=1"
    params = []

    if instance_filter:
        query += " AND instance = ?"
        params.append(instance_filter)
    if action_filter:
        query += " AND action = ?"
        params.append(action_filter)
    if setting_filter:
        query += " AND setting = ?"
        params.append(setting_filter)

    query += " ORDER BY id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    cursor.execute(query, params)
    rows = cursor.fetchall()

    columns = [description[0] for description in cursor.description]
    results = []
    for row in rows:
        entry = dict(zip(columns, row))
        # Deserialize item_key and JSON fields
        if "item_key" in entry and entry["item_key"]:
            try:
                entry["item_key"] = _deserialize_item_key(entry["item_key"])
            except Exception:
                pass
        if "before" in entry and entry["before"]:
            try:
                entry["before"] = _deserialize_dict(entry["before"])
            except Exception:
                pass
        if "after" in entry and entry["after"]:
            try:
                entry["after"] = _deserialize_dict(entry["after"])
            except Exception:
                pass

        results.append(entry)

    conn.close()
    return results


def get_instance_state(name: str) -> dict[str, Any] | None:
    """Get the state of an instance."""
    conn = sqlite3.connect(get_db_path())  # type: ignore
    cursor = conn.cursor()

    cursor.execute("SELECT status, drift_fingerprint, last_check_at FROM instance_state WHERE name = ?", (name,))
    row = cursor.fetchone()

    if row:
        result = {
            "status": row[0],
            "drift_fingerprint": row[1],
            "last_check_at": row[2],
        }
    else:
        result = None

    conn.close()
    return result


def update_instance_state(
    name: str,
    status: str,
    drift_fingerprint: str | None = None,
) -> None:
    """Update the state of an instance."""
    conn = sqlite3.connect(get_db_path())  # type: ignore
    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT INTO instance_state (name, status, drift_fingerprint, last_check_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            status = excluded.status,
            drift_fingerprint = excluded.drift_fingerprint,
            last_check_at = datetime('now')
        """,
        (name, status, drift_fingerprint, None),  # last_check_at updated via trigger or application logic
    )

    conn.commit()
    conn.close()


def get_history_by_item_key(
    item_key: tuple[Any, ...],
    setting: str,
) -> list[dict[str, Any]]:
    """Get all history entries for a specific item."""
    conn = sqlite3.connect(get_db_path())  # type: ignore
    cursor = conn.cursor()

    query = """
        SELECT * FROM history
        WHERE item_key = ? AND setting = ?
        ORDER BY id DESC
    """
    cursor.execute(query, (_serialize_item_key(item_key), setting))
    rows = cursor.fetchall()

    columns = [description[0] for description in cursor.description]
    results = []
    for row in rows:
        entry = dict(zip(columns, row))
        if "before" in entry and entry["before"]:
            try:
                entry["before"] = _deserialize_dict(entry["before"])
            except Exception:
                pass
        if "after" in entry and entry["after"]:
            try:
                entry["after"] = _deserialize_dict(entry["after"])
            except Exception:
                pass

        results.append(entry)

    conn.close()
    return results


def _serialize_item_key(key: tuple[Any, ...]) -> str:
    """Serialize item key to JSON string."""
    import json
    return json.dumps(list(key), sort_keys=True)


def _deserialize_item_key(s: str) -> tuple[Any, ...]:
    """Deserialize item key from JSON string."""
    import json
    return tuple(json.loads(s))


def _serialize_dict(d: dict[str, Any] | None) -> str | None:
    """Serialize dict to JSON string."""
    import json
    if d is None:
        return None
    return json.dumps(d, sort_keys=True)


def _deserialize_dict(s: str | None) -> dict[str, Any] | None:
    """Deserialize dict from JSON string."""
    import json
    if s is None:
        return None
    return json.loads(s)