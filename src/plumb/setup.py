"""Setup: Instances entered in the UI, stored in SQLite with encrypted passwords (ADR-0002)."""

from __future__ import annotations

import asyncio
import base64
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import ValidationError

from .config import AppConfig, ConfigError, InstanceConfig
from .items import SETTING_LABELS
from .pihole import InstanceUnreachable, PiholeClient, PiholeError

SCHEMA = "CREATE TABLE IF NOT EXISTS instances (pos INTEGER PRIMARY KEY, data TEXT NOT NULL)"


class PasswordsUnreadable(Exception):
    """The stored passwords were encrypted with a different PLUMB_SECRET_KEY."""

    def __init__(self, instances: list[InstanceConfig]):
        self.instances = instances  # names, URLs and TLS options, with no passwords


def _fernet(secret_key: str) -> Fernet:
    key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"plumb instance passwords"
    ).derive(secret_key.encode())
    return Fernet(base64.urlsafe_b64encode(key))


class InstanceStore:
    """The Primary (position 0) and Replicas saved by Setup."""

    def __init__(self, path: Path, secret_key: str):
        self.path = path
        self._fernet = _fernet(secret_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute(SCHEMA)

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def has_any(self) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM instances LIMIT 1").fetchone() is not None

    def save(self, instances: list[InstanceConfig]) -> None:
        rows = []
        for pos, inst in enumerate(instances):
            data = inst.model_dump(mode="json", exclude={"password"})
            pw = inst.password
            data["password"] = (
                self._fernet.encrypt(pw.get_secret_value().encode()).decode() if pw else None
            )
            rows.append((pos, json.dumps(data)))
        with self._db() as db:  # one transaction: all or nothing
            db.execute("DELETE FROM instances")
            db.executemany("INSERT INTO instances (pos, data) VALUES (?, ?)", rows)

    def load(self) -> list[InstanceConfig]:
        with self._db() as db:
            rows = [json.loads(r[0]) for r in db.execute("SELECT data FROM instances ORDER BY pos")]
        out, unreadable = [], False
        for data in rows:
            token = data.pop("password")
            if token is not None:
                try:
                    data["password"] = self._fernet.decrypt(token.encode()).decode()
                except InvalidToken:
                    unreadable = True
            try:
                out.append(InstanceConfig.model_validate(data))
            except ValidationError as err:
                msg = err.errors()[0]["msg"].removeprefix("Value error, ")
                raise ConfigError(
                    f"A stored Instance is invalid: {msg} It was saved by an older Plumb. "  # noqa: S608 - a message
                    f"To fix it, stop Plumb, run: sqlite3 {self.path} "
                    "'DELETE FROM instances', "
                    "then start Plumb and redo Setup. History is kept."
                ) from None
        if unreadable:
            raise PasswordsUnreadable([i.model_copy(update={"password": None}) for i in out])
        return out


def attach_stored_instances(cfg: AppConfig, store: InstanceStore) -> list[InstanceConfig] | None:
    """Fill cfg from the store. Returns Instances to pre-fill Setup with when passwords can't be
    read, otherwise None. Instances in both config.yml and the store is an error."""
    if not store.has_any():
        return None
    if cfg.primary is not None:
        raise ConfigError(
            "Instances are set in both config.yml and the database (from Setup); remove one"
        )
    try:
        primary, *replicas = store.load()
    except PasswordsUnreadable as err:
        return err.instances
    cfg.primary, cfg.replicas = primary, replicas
    return None


@dataclass
class ConnectionResult:
    ok: bool
    message: str
    counts: list[tuple[str, int]] = field(default_factory=list)
    no_api_password: bool = False


async def try_connection(inst: InstanceConfig, client_factory=PiholeClient) -> ConnectionResult:
    """Prove the Instance answers, accepts the password and returns every Shared setting."""
    try:
        async with client_factory(inst) as client:
            snap = await client.snapshot()
            no_pw = not client.has_api_password
    except InstanceUnreachable:
        return ConnectionResult(
            False,
            f"{inst.name} didn't answer at {inst.url}. Check the URL and that the Pi-hole is "
            "running. A self-signed certificate needs “Don't verify TLS certificate”.",
        )
    except PiholeError as err:
        if "authentication failed" in str(err):
            if inst.password is None:
                return ConnectionResult(
                    False, f"{inst.name} needs a password. Enter its app password."
                )
            return ConnectionResult(
                False, f"{inst.name} rejected the password. Check the app password."
            )
        return ConnectionResult(
            False, f"{inst.name} answered, but reading its settings failed: {err}"
        )
    except Exception as err:  # noqa: BLE001 - any other failure is shown, never a 500
        return ConnectionResult(False, f"{inst.name} couldn't be read: {type(err).__name__}")
    counts = [(SETTING_LABELS[s], len(items)) for s, items in snap.items()]
    return ConnectionResult(True, f"Connected to {inst.name}.", counts, no_pw)


async def try_all(
    instances: list[InstanceConfig], client_factory=PiholeClient
) -> list[ConnectionResult]:
    return list(await asyncio.gather(*(try_connection(i, client_factory) for i in instances)))
