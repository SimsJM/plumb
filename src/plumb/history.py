"""SQLite storage for History and each Instance's last-known state."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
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


# shortcut: no retention, History is kept forever; add retention_days (ROADMAP v0.2)
class HistoryStore:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            self._db.commit()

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
    def _where(instance: str | None, action: str | None, setting: Setting | None):
        clauses, args = [], []
        for column, value in (("instance", instance), ("action", action), ("setting", setting)):
            if value:
                clauses.append(f"{column} = ?")
                args.append(str(value))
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
