"""SQLite storage for History and each Instance's last-known state."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from .diff import Status
from .items import Item, Key, Setting, item_from_json, item_to_json

SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
  id                INTEGER PRIMARY KEY,
  at                TEXT NOT NULL,
  actor             TEXT NOT NULL,
  action            TEXT NOT NULL CHECK (action IN ('revert','promote','undo')),
  instance          TEXT NOT NULL,
  setting           TEXT NOT NULL,
  item_key          TEXT NOT NULL,
  before            TEXT,
  after             TEXT,
  undo_of           INTEGER REFERENCES history(id),
  ok                INTEGER NOT NULL,
  error             TEXT
);
CREATE INDEX IF NOT EXISTS history_at ON history(at DESC);
CREATE INDEX IF NOT EXISTS history_item ON history(instance, setting, item_key, id);
CREATE TABLE IF NOT EXISTS instance_state (
  name              TEXT PRIMARY KEY,
  status            TEXT NOT NULL,
  drift_fingerprint TEXT NOT NULL DEFAULT '',
  last_check_at     TEXT
);
CREATE TABLE IF NOT EXISTS setting_changes (
  id                INTEGER PRIMARY KEY,
  at                TEXT NOT NULL,
  actor             TEXT NOT NULL,
  instance          TEXT NOT NULL,  -- '' for a setting that isn't about one Instance
  change            TEXT NOT NULL,  -- auto_revert_on, auto_revert_off, or a setting's label
  before            TEXT,
  after             TEXT
);
CREATE TABLE IF NOT EXISTS auto_revert_state (
  instance          TEXT NOT NULL,
  role              TEXT NOT NULL CHECK (role IN ('primary','replica')),
  state             TEXT NOT NULL,
  PRIMARY KEY (instance, role)
);
"""


@dataclass
class HistoryEntry:
    id: int | None
    at: datetime
    actor: str
    action: Literal["revert", "promote", "undo"]
    instance: str
    setting: Setting
    item_key: Key
    before: Item | None
    after: Item | None
    undo_of: int | None
    ok: bool
    error: str | None


@dataclass
class SettingChange:
    """A change to how Plumb treats an Instance, shown in History. Nothing to Undo."""

    id: int | None
    at: datetime
    actor: str
    instance: str
    change: str  # "auto_revert_on", "auto_revert_off", or a setting's label (task 38)
    before: str | None = None
    after: str | None = None


@dataclass
class InstanceState:
    name: str
    status: Status
    drift_fingerprint: str
    last_check_at: datetime | None  # the last Check this Instance answered


def _entry(row: sqlite3.Row) -> HistoryEntry:
    return HistoryEntry(
        id=row["id"],
        at=datetime.fromisoformat(row["at"]),
        actor=row["actor"],
        action=row["action"],
        instance=row["instance"],
        setting=Setting(row["setting"]),
        item_key=tuple(json.loads(row["item_key"])),
        before=item_from_json(row["before"]),
        after=item_from_json(row["after"]),
        undo_of=row["undo_of"],
        ok=bool(row["ok"]),
        error=row["error"],
    )


class HistoryStore:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._widen_setting_changes()
            self._db.executescript(SCHEMA)
            self._db.commit()

    def _widen_setting_changes(self) -> None:
        """Task 30's table only allowed Auto-revert changes; rebuild it once, keeping its rows."""
        row = self._db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'setting_changes'"
        ).fetchone()
        if row and "CHECK (change IN" in row[0]:
            copy = (
                "INSERT INTO setting_changes (id, at, actor, instance, change)"  # noqa: S608
                " SELECT id, at, actor, instance, change FROM setting_changes_old;"
            )
            self._db.executescript(
                "ALTER TABLE setting_changes RENAME TO setting_changes_old;"
                + SCHEMA
                + copy
                + "DROP TABLE setting_changes_old;"
            )

    def older_than(self, cutoff: datetime) -> int:
        """How many History rows, writes and setting changes, are older than cutoff."""
        at = cutoff.isoformat()  # ISO timestamps in UTC sort as text
        return sum(
            self._db.execute(f"SELECT COUNT(*) FROM {t} WHERE at < ?", (at,)).fetchone()[0]  # noqa: S608
            for t in ("history", "setting_changes")
        )

    def prune(self, cutoff: datetime) -> int:
        """Delete History rows older than cutoff (task 42). Returns how many went."""
        with self._lock:
            n = sum(
                self._db.execute(f"DELETE FROM {t} WHERE at < ?", (cutoff.isoformat(),)).rowcount  # noqa: S608
                for t in ("history", "setting_changes")
            )
            self._db.commit()
        return n

    def close(self) -> None:
        self._db.close()

    def record(self, entry: HistoryEntry) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO history (at, actor, action, instance, setting, item_key, before,"
                " after, undo_of, ok, error) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    entry.at.isoformat(),
                    entry.actor,
                    entry.action,
                    entry.instance,
                    entry.setting.value,
                    json.dumps(list(entry.item_key)),
                    item_to_json(entry.before),
                    item_to_json(entry.after),
                    entry.undo_of,
                    int(entry.ok),
                    entry.error,
                ),
            )
            self._db.commit()
            entry.id = cur.lastrowid
            return cur.lastrowid

    def get(self, entry_id: int) -> HistoryEntry | None:
        row = self._db.execute("SELECT * FROM history WHERE id = ?", (entry_id,)).fetchone()
        return _entry(row) if row else None

    @staticmethod
    def _where(
        instance: str | None = None,
        action: str | None = None,
        setting: Setting | None = None,
        actor: str | None = None,
        failed: bool = False,
        since: str | None = None,
        until: str | None = None,
    ):
        """WHERE for History's filters. actor "you" means a person (admin, or anonymous with
        auth: none). since and until are UTC dates (YYYY-MM-DD), both included."""
        clauses, args = [], []
        for column, value in (("instance", instance), ("action", action), ("setting", setting)):
            if value:
                clauses.append(f"{column} = ?")
                args.append(str(value))
        if actor == "you":
            clauses.append("actor IN ('admin', 'anonymous')")
        elif actor:
            clauses.append("actor = ?")
            args.append(actor)
        if failed:
            clauses.append("ok = 0")
        if since:
            clauses.append("at >= ?")  # ISO timestamps sort as text, so a date is midnight
            args.append(since)
        if until:
            clauses.append("at < ?")
            args.append((date.fromisoformat(until) + timedelta(days=1)).isoformat())
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", args

    def list(
        self,
        *,
        instance: str | None = None,
        action: str | None = None,
        setting: Setting | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HistoryEntry]:
        where, args = self._where(instance, action, setting)
        rows = self._db.execute(
            f"SELECT * FROM history{where} ORDER BY at DESC, id DESC LIMIT ? OFFSET ?",  # noqa: S608
            (*args, limit, offset),
        ).fetchall()
        return [_entry(r) for r in rows]

    def count(
        self,
        *,
        instance: str | None = None,
        action: str | None = None,
        setting: Setting | None = None,
    ) -> int:
        where, args = self._where(instance, action, setting)
        return self._db.execute(f"SELECT COUNT(*) FROM history{where}", args).fetchone()[0]  # noqa: S608

    def record_change(self, change: SettingChange) -> None:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO setting_changes (at, actor, instance, change, before, after)"
                " VALUES (?,?,?,?,?,?)",
                (
                    change.at.isoformat(),
                    change.actor,
                    change.instance,
                    change.change,
                    change.before,
                    change.after,
                ),
            )
            self._db.commit()
            change.id = cur.lastrowid

    def timeline(
        self,
        *,
        instance: str | None = None,
        action: str | None = None,
        setting: Setting | None = None,
        actor: str | None = None,
        failed: bool = False,
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[HistoryEntry | SettingChange], int]:
        """History's page: writes and setting changes, newest first, and the total. An action,
        Shared setting or failed filter matches writes only; action "settings" matches changes
        only. Instance, actor and dates match both."""
        shared = {"instance": instance, "actor": actor, "since": since, "until": until}
        changes = action in (None, "settings") and setting is None and not failed
        writes = action != "settings"
        parts, all_args = [], []
        if writes:
            where, args = self._where(action=action, setting=setting, failed=failed, **shared)
            parts.append(f"SELECT 'write' AS kind, id, at FROM history{where}")  # noqa: S608
            all_args += args
        if changes:
            where, args = self._where(**shared)
            parts.append(f"SELECT 'change' AS kind, id, at FROM setting_changes{where}")  # noqa: S608
            all_args += args
        if not parts:
            return [], 0
        union = " UNION ALL ".join(parts)
        total = self._db.execute(f"SELECT COUNT(*) FROM ({union})", all_args).fetchone()[0]  # noqa: S608
        rows = self._db.execute(
            f"SELECT kind, id FROM ({union}) ORDER BY at DESC, id DESC LIMIT ? OFFSET ?",  # noqa: S608
            (*all_args, limit, offset),
        ).fetchall()
        out: list[HistoryEntry | SettingChange] = []
        for kind, row_id in rows:
            if kind == "write":
                out.append(self.get(row_id))
            else:
                r = self._db.execute(
                    "SELECT * FROM setting_changes WHERE id = ?", (row_id,)
                ).fetchone()
                out.append(
                    SettingChange(
                        r["id"],
                        datetime.fromisoformat(r["at"]),
                        r["actor"],
                        r["instance"],
                        r["change"],
                        r["before"],
                        r["after"],
                    )
                )
        return out, total

    def superseded(self, ids: list[int]) -> set[int]:
        """Of these entries, the ones a later successful change to the same Item replaced."""
        if not ids:
            return set()
        marks = ",".join("?" * len(ids))
        rows = self._db.execute(
            f"SELECT h.id FROM history h WHERE h.id IN ({marks}) AND EXISTS ("  # noqa: S608
            " SELECT 1 FROM history l WHERE l.ok = 1 AND l.id > h.id"
            " AND l.instance = h.instance AND l.setting = h.setting AND l.item_key = h.item_key)",
            ids,
        ).fetchall()
        return {r[0] for r in rows}

    def get_state(self, name: str) -> InstanceState | None:
        row = self._db.execute("SELECT * FROM instance_state WHERE name = ?", (name,)).fetchone()
        if not row:
            return None
        at = row["last_check_at"]
        return InstanceState(
            row["name"],
            row["status"],
            row["drift_fingerprint"],
            datetime.fromisoformat(at) if at else None,
        )

    def set_state(self, state: InstanceState) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO instance_state (name, status, drift_fingerprint, last_check_at)"
                " VALUES (?,?,?,?) ON CONFLICT(name) DO UPDATE SET status=excluded.status,"
                " drift_fingerprint=excluded.drift_fingerprint,"
                " last_check_at=excluded.last_check_at",
                (
                    state.name,
                    state.status,
                    state.drift_fingerprint,
                    state.last_check_at.isoformat() if state.last_check_at else None,
                ),
            )
            self._db.commit()

    def load_auto_revert(self) -> dict[tuple[str, str], dict]:
        """Auto-revert's saved state, by (Instance, "primary" or "replica")."""
        rows = self._db.execute("SELECT * FROM auto_revert_state").fetchall()
        return {(r["instance"], r["role"]): json.loads(r["state"]) for r in rows}

    def save_auto_revert(self, instance: str, role: str, state: dict | None) -> None:
        """Replace one Instance's Auto-revert state; None deletes it."""
        with self._lock:
            if state is None:
                self._db.execute(
                    "DELETE FROM auto_revert_state WHERE instance = ? AND role = ?",
                    (instance, role),
                )
            else:
                self._db.execute(
                    "INSERT OR REPLACE INTO auto_revert_state (instance, role, state)"
                    " VALUES (?,?,?)",
                    (instance, role, json.dumps(state)),
                )
            self._db.commit()
