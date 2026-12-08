"""Settings edited on the Settings page, stored in SQLite (task 38). Notification URLs often
hold tokens, so they're encrypted like Pi-hole passwords (ADR-0002) and never shown back."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

from cryptography.fernet import InvalidToken

from .config import AppConfig, NotificationsConfig
from .setup import _fernet

log = logging.getLogger("plumb")
MANAGED = (
    "check_interval_seconds",
    "public_url",
    "check_for_updates",
    "notifications",
    "history_retention_days",
)
MIN_INTERVAL = 30
LABELS = {
    "check_interval_seconds": "Check interval",
    "public_url": "Public URL",
    "check_for_updates": "Update notice",
    "notification_urls": "Notification URLs",
    "history_retention_days": "History retention",
}


def current(cfg: AppConfig) -> dict[str, Any]:
    """The managed settings as plain values."""
    return {
        "check_interval_seconds": cfg.check_interval_seconds,
        "public_url": cfg.public_url,
        "check_for_updates": cfg.check_for_updates,
        "notifications": cfg.notifications.model_dump(),
        "history_retention_days": cfg.history_retention_days,
    }


def apply(cfg: AppConfig, values: dict[str, Any]) -> None:
    cfg.check_interval_seconds = int(values["check_interval_seconds"])
    cfg.public_url = values["public_url"] or None
    cfg.check_for_updates = bool(values["check_for_updates"])
    cfg.notifications = NotificationsConfig.model_validate(values["notifications"])
    cfg.history_retention_days = values.get("history_retention_days")  # absent before task 42


def changes(old: dict[str, Any], new: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(label, before, after) for each setting that changed, for History. URLs never appear."""

    def word(v: Any) -> str:
        if isinstance(v, bool):
            return "on" if v else "off"
        return "none" if v is None else str(v)

    out = []
    if old["check_interval_seconds"] != new["check_interval_seconds"]:
        before, after = old["check_interval_seconds"], new["check_interval_seconds"]
        out.append((LABELS["check_interval_seconds"], f"{before} s", f"{after} s"))
    days = old.get("history_retention_days"), new.get("history_retention_days")
    if days[0] != days[1]:
        before, after = (f"{d} days" if d else "forever" for d in days)
        out.append((LABELS["history_retention_days"], before, after))
    for key in ("public_url", "check_for_updates"):
        if old[key] != new[key]:
            out.append((LABELS[key], word(old[key]), word(new[key])))
    o, n = old["notifications"], new["notifications"]
    if o["urls"] != n["urls"]:
        out.append((LABELS["notification_urls"], f"{len(o['urls'])} set", f"{len(n['urls'])} set"))
    for event, on in n["events"].items():
        if o["events"].get(event) != on:
            out.append((f"Notify {event}", word(o["events"].get(event)), word(on)))
    return out


class SettingsStore:
    def __init__(self, path: Path, secret_key: str):
        self.path = path
        self._fernet = _fernet(secret_key)
        with self._db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS settings"
                " (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL)"
            )

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def load(self) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT data FROM settings WHERE id = 1").fetchone()
        if row is None:
            return None
        values = json.loads(row[0])
        urls = []
        for token in values["notifications"]["urls"]:
            try:
                urls.append(self._fernet.decrypt(token.encode()).decode())
            except InvalidToken:  # PLUMB_SECRET_KEY changed: these must be entered again
                log.warning("A saved notification URL can't be read; enter it on Settings again")
        values["notifications"]["urls"] = urls
        return values

    def save(self, values: dict[str, Any]) -> None:
        data = json.loads(json.dumps(values))  # a copy
        data["notifications"]["urls"] = [
            self._fernet.encrypt(u.encode()).decode() for u in values["notifications"]["urls"]
        ]
        with self._db() as db:
            db.execute(
                "INSERT INTO settings (id, data) VALUES (1, ?)"
                " ON CONFLICT(id) DO UPDATE SET data = excluded.data",
                (json.dumps(data),),
            )
