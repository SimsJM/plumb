"""In-memory stand-in for PiholeClient, used by the unit tests."""

from __future__ import annotations

import copy

from plumb.config import AppConfig, InstanceConfig
from plumb.items import Item, Setting, Snapshot, empty_snapshot
from plumb.pihole import InstanceUnreachable, LoginFailed, PiholeError

DEFAULT_GROUP = Item(Setting.GROUPS, ("Default",), {"enabled": True, "comment": ""})


class FakePihole:
    def __init__(self, name: str, *items: Item):
        self.name = name
        self.state: Snapshot = empty_snapshot()
        self.put(DEFAULT_GROUP, *items)
        self.calls: list[tuple] = []
        self.unreachable = False
        self.login_fails = False  # answers, but rejects the app password
        self.fail_on: set = set()  # Item keys whose writes raise PiholeError
        self.fail_error = "HTTP 400 rejected"
        self.uptime = 10**6  # FTL uptime in seconds
        self.gravity_stamp = 1  # gravity.last_update; bump it to fake Pi-hole's own gravity run
        self.gravity_error: str | None = None
        self.sessions = 0
        self.has_api_password = True
        self.app_sudo: bool | None = True  # what config_writes_allowed answers
        self.health: list[dict] = []  # what blocklist_health answers

    def put(self, *items: Item) -> None:
        for item in items:
            self.state[item.setting][item.key] = item

    def remove(self, item: Item) -> None:
        self.state[item.setting].pop(item.key, None)

    def get(self, setting: Setting, key) -> Item | None:
        return self.state[setting].get(key)

    def _check(self):
        if self.unreachable:
            raise InstanceUnreachable(f"{self.name}: ConnectError")
        if self.login_fails:
            raise LoginFailed(f"{self.name}: authentication failed")

    async def __aenter__(self):
        self._check()
        self.sessions += 1
        self.calls.append(("login",))
        return self

    async def __aexit__(self, *exc):
        self.sessions -= 1
        self.calls.append(("logout",))

    async def snapshot(self) -> Snapshot:
        self._check()
        self.calls.append(("snapshot",))
        return copy.deepcopy(self.state)

    async def config_writes_allowed(self) -> bool | None:
        return self.app_sudo

    async def group_ids(self) -> dict[str, int]:
        return {key[0]: i for i, key in enumerate(self.state[Setting.GROUPS])}

    async def blocklist_health(self) -> list[dict]:
        self._check()
        return self.health

    def _write(self, op: str, item: Item):
        self._check()
        self.calls.append((op, item.setting, item.key))
        if item.key in self.fail_on:
            raise PiholeError(f"{self.name}: {self.fail_error}")

    async def create(self, item: Item) -> None:
        self._write("create", item)
        self.put(item)

    async def update(self, item: Item) -> None:
        self._write("update", item)
        self.put(item)

    async def delete(self, item: Item) -> None:
        self._write("delete", item)
        self.remove(item)

    async def run_gravity(self, timeout: float = 600) -> None:
        self._check()
        self.calls.append(("gravity",))
        if self.gravity_error:
            raise PiholeError(self.gravity_error)
        self.gravity_stamp += 1

    async def gravity_updated(self) -> int:
        self._check()
        return self.gravity_stamp

    async def ftl_uptime(self) -> float:
        self._check()
        return self.uptime


def fake_factory(fakes: dict[str, FakePihole]):
    def factory(cfg: InstanceConfig) -> FakePihole:
        return fakes[cfg.name]

    return factory


def make_config(tmp_path, replicas=("ph2",), **kw) -> AppConfig:
    return AppConfig(
        primary=InstanceConfig(name="ph1", url="https://ph1", password="x"),
        replicas=[InstanceConfig(name=n, url=f"https://{n}", password="x") for n in replicas],
        secret_key="k" * 32,
        admin_password="admin",
        database=tmp_path / "plumb.db",
        **kw,
    )


def bl(url: str, comment: str = "", groups=("Default",), enabled: bool = True) -> Item:
    return Item(
        Setting.BLOCKLISTS,
        (url, "block"),
        {"enabled": enabled, "comment": comment, "groups": list(groups)},
    )


def dom(domain: str, comment: str = "", groups=("Default",)) -> Item:
    return Item(
        Setting.DOMAINS,
        (domain, "deny", "exact"),
        {"enabled": True, "comment": comment, "groups": list(groups)},
    )


def group(name: str, comment: str = "") -> Item:
    return Item(Setting.GROUPS, (name,), {"enabled": True, "comment": comment})
