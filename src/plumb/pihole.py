"""Async client for one Pi-hole v6 Instance: one session per use, always logged out."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from .config import InstanceConfig
from .items import Item, Setting, Snapshot, dns_value, normalise, to_payload

log = logging.getLogger(__name__)

TIMEOUT = 10.0
# How long to wait for FTL to restart after a CNAME write, or to load new lists after gravity.
RESTART_TIMEOUT = 30.0
# Pi-hole's /api/lists `status` codes (see docs/API-NOTES.md: not yet checked on a live Pi-hole).
BLOCKLIST_STATUS = {
    1: "updated",
    2: "unchanged",
    3: "failed, using the cached copy",
    4: "failed, no copy",
}


class InstanceUnreachable(Exception):
    """Connection error, timeout or 5xx: the Instance didn't answer properly."""


class PiholeError(Exception):
    """A 4xx or an unexpected response."""


class LoginFailed(PiholeError):
    """The Pi-hole answered but rejected Plumb's app password."""


def _seg(value: str) -> str:
    return quote(value, safe="")


def _iso(unix: float | None) -> str | None:
    return datetime.fromtimestamp(unix, UTC).isoformat() if unix else None


class PiholeClient:
    def __init__(self, cfg: InstanceConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg
        self.name = cfg.name
        verify: Any = str(cfg.ca_cert) if cfg.ca_cert else cfg.verify_tls
        self._http = httpx.AsyncClient(
            base_url=cfg.url, verify=verify, timeout=TIMEOUT, transport=transport
        )
        self._sid: str | None = None
        self._app_login = False  # logged in with an app password, which needs app_sudo for config
        self._group_ids: dict[str, int] | None = None

    # -- session ---------------------------------------------------------------

    async def __aenter__(self) -> PiholeClient:
        try:
            data = await self._request(
                "POST",
                "/api/auth",
                json={"password": pw.get_secret_value() if (pw := self.cfg.password) else ""},
            )
            session = data.get("session") or {}
            if not session.get("valid"):
                raise LoginFailed(f"{self.name}: authentication failed")
            # A Pi-hole with no password set answers valid with no sid: no header is needed.
            self._sid = session.get("sid")
            self._app_login = "app" in str(session.get("message", ""))
            if self._sid is None:
                log.warning(
                    "%s has no API password set; anyone on the network can change it", self.name
                )
            return self
        except BaseException:
            await self._http.aclose()
            raise

    async def __aexit__(self, *exc: object) -> None:
        try:
            if self._sid:
                await self._http.delete("/api/auth", headers=self._headers())
        except Exception as err:  # noqa: BLE001 - logout failure must not hide the real error
            log.warning("%s: logout failed: %s", self.name, type(err).__name__)
        finally:
            self._sid = None
            await self._http.aclose()

    @property
    def has_api_password(self) -> bool:
        """After login: False when the Pi-hole let us in without one (valid session, no sid)."""
        return self._sid is not None

    async def config_writes_allowed(self) -> bool | None:
        """Whether Plumb can write Local DNS and CNAME records here. They live in Pi-hole's
        config, which an app password may change only with webserver.api.app_sudo on.
        None when Pi-hole doesn't say."""
        if self._sid is None or not self._app_login:
            return True
        try:
            data = await self._request("GET", "/api/config/webserver/api/app_sudo")
        except PiholeError:
            return None
        value = data.get("config", {}).get("webserver", {}).get("api", {}).get("app_sudo")
        return value if isinstance(value, bool) else None

    def _headers(self) -> dict[str, str]:
        return {"X-FTL-SID": self._sid} if self._sid else {}

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = await self._http.request(method, path, headers=self._headers(), **kwargs)
        except httpx.TransportError as err:
            raise InstanceUnreachable(f"{self.name}: {type(err).__name__}") from err
        if resp.status_code >= 500:
            raise InstanceUnreachable(f"{self.name}: HTTP {resp.status_code}")
        if resp.status_code == 401 and path == "/api/auth":
            raise LoginFailed(f"{self.name}: authentication failed")
        if resp.status_code >= 400:
            message = ""
            with contextlib.suppress(ValueError, AttributeError):
                message = resp.json().get("error", {}).get("message", "")
            raise PiholeError(f"{self.name}: HTTP {resp.status_code} {message}".rstrip())
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            return {}

    # -- reads -----------------------------------------------------------------

    async def _raw(self, setting: Setting) -> list[Any]:
        match setting:
            case Setting.GROUPS:
                return (await self._request("GET", "/api/groups")).get("groups", [])
            case Setting.BLOCKLISTS:
                return (await self._request("GET", "/api/lists")).get("lists", [])
            case Setting.DOMAINS:
                return (await self._request("GET", "/api/domains")).get("domains", [])
            case Setting.CLIENTS:
                return (await self._request("GET", "/api/clients")).get("clients", [])
            case Setting.LOCAL_DNS:
                data = await self._request("GET", "/api/config/dns/hosts")
                return data.get("config", {}).get("dns", {}).get("hosts", [])
            case Setting.CNAMES:
                data = await self._request("GET", "/api/config/dns/cnameRecords")
                return data.get("config", {}).get("dns", {}).get("cnameRecords", [])

    async def snapshot(self) -> Snapshot:
        groups = await self._raw(Setting.GROUPS)
        names = {g["id"]: g["name"] for g in groups}
        self._group_ids = {name: gid for gid, name in names.items()}
        snap: Snapshot = {Setting.GROUPS: normalise(Setting.GROUPS, groups, names)}
        for setting in Setting:
            if setting is not Setting.GROUPS:
                snap[setting] = normalise(setting, await self._raw(setting), names)
        return snap

    async def group_ids(self) -> dict[str, int]:
        groups = await self._raw(Setting.GROUPS)
        self._group_ids = {g["name"]: g["id"] for g in groups}
        return self._group_ids

    async def blocklist_health(self) -> list[dict]:
        return [
            {
                "address": raw.get("address", ""),
                "type": raw.get("type", ""),
                "enabled": bool(raw.get("enabled")),
                "status": BLOCKLIST_STATUS.get(raw.get("status"), "unknown"),
                "domains": raw.get("number"),
                "updated": _iso(raw.get("date_updated")),
            }
            for raw in await self._raw(Setting.BLOCKLISTS)
        ]

    # -- writes ----------------------------------------------------------------

    def _item_path(self, item: Item) -> tuple[str, dict[str, str]]:
        match item.setting:
            case Setting.GROUPS:
                return f"/api/groups/{_seg(item.key[0])}", {}
            case Setting.BLOCKLISTS:
                address, list_type = item.key
                return f"/api/lists/{_seg(address)}", {"type": list_type}
            case Setting.DOMAINS:
                domain, dtype, kind = item.key
                return f"/api/domains/{_seg(dtype)}/{_seg(kind)}/{_seg(domain)}", {}
            case Setting.CLIENTS:
                return f"/api/clients/{_seg(item.key[0])}", {}
            case Setting.LOCAL_DNS:
                return f"/api/config/dns/hosts/{_seg(dns_value(item))}", {}
            case Setting.CNAMES:
                return f"/api/config/dns/cnameRecords/{_seg(dns_value(item))}", {}

    async def create(self, item: Item) -> None:
        if item.setting in (Setting.LOCAL_DNS, Setting.CNAMES):
            path, _ = self._item_path(item)
            if item.setting is Setting.CNAMES:
                await self._write_cname("PUT", path)
            else:
                await self._request("PUT", path)
            return
        body = to_payload(item, await self.group_ids() if "groups" in item.fields else {})
        match item.setting:
            case Setting.GROUPS:
                await self._request("POST", "/api/groups", json={"name": item.key[0], **body})
            case Setting.BLOCKLISTS:
                address, list_type = item.key
                await self._request(
                    "POST",
                    "/api/lists",
                    params={"type": list_type},
                    json={"address": address, **body},
                )
            case Setting.DOMAINS:
                domain, dtype, kind = item.key
                await self._request(
                    "POST",
                    f"/api/domains/{_seg(dtype)}/{_seg(kind)}",
                    json={"domain": domain, **body},
                )
            case Setting.CLIENTS:
                await self._request("POST", "/api/clients", json={"client": item.key[0], **body})

    async def update(self, item: Item) -> None:
        if item.setting is Setting.LOCAL_DNS:
            return  # identity is the whole record, so there is nothing else to change
        if item.setting is Setting.CNAMES:
            await self.delete(item)
            await self.create(item)
            return
        body = to_payload(item, await self.group_ids() if "groups" in item.fields else {})
        path, params = self._item_path(item)
        if item.setting is Setting.BLOCKLISTS:
            body["type"] = item.key[1]
        if item.setting is Setting.GROUPS:
            body["name"] = item.key[0]
        await self._request("PUT", path, params=params, json=body)

    async def delete(self, item: Item) -> None:
        if item.setting is Setting.GROUPS and item.key[0] == "Default":
            raise PiholeError("the Default group cannot be deleted")
        path, params = self._item_path(item)
        if item.setting in (Setting.LOCAL_DNS, Setting.CNAMES):
            # Pi-hole matches the stored text exactly (case, spacing, ttl), not our normalised form.
            raw = next(
                (
                    r
                    for r in await self._raw(item.setting)
                    if r and item.key in normalise(item.setting, [r], {})
                ),
                dns_value(item),
            )
            path = f"{path.rsplit('/', 1)[0]}/{_seg(raw)}"
        if item.setting is Setting.CNAMES:
            await self._write_cname("DELETE", path)
        else:
            await self._request("DELETE", path, params=params)

    async def _wait_until(self, done: Callable[[], Awaitable[bool]]) -> bool:
        """Poll done() through FTL restarts. False if it isn't true within RESTART_TIMEOUT."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + RESTART_TIMEOUT
        while loop.time() < deadline:
            with contextlib.suppress(InstanceUnreachable):
                if await done():
                    return True
            await asyncio.sleep(0.1)
        return False

    async def ftl_uptime(self) -> float:
        """Seconds since FTL last started."""
        return (await self._request("GET", "/api/info/ftl")).get("ftl", {}).get("uptime", 0)

    async def _write_cname(self, method: str, path: str) -> None:
        # Writing dns.cnameRecords makes FTL restart itself (about 1.5 s on 2025.04.0, sessions
        # kept). Its web server keeps answering while it shuts down, so "did it go away" can't
        # tell; FTL's uptime resetting can. Writes sent before it's back can be lost.
        last = await self.ftl_uptime()
        await self._request(method, path)

        async def restarted() -> bool:
            nonlocal last
            up = await self.ftl_uptime()
            back, last = up < last, up
            return back

        if not await self._wait_until(restarted):
            await self.ftl_uptime()  # raises InstanceUnreachable if it never came back
            log.warning("%s: FTL didn't restart after a CNAME change", self.name)

    async def gravity_updated(self) -> int:
        """gravity.last_update: changes each time FTL loads a rebuilt gravity database."""
        data = await self._request("GET", "/api/stats/summary")
        return data.get("gravity", {}).get("last_update", 0)

    async def run_gravity(self, timeout: float = 600) -> None:
        # Just after FTL starts (a CNAME write restarts it) last_update reads 0 until its
        # database thread first looks, about a second, and that look loads nothing. Taken as
        # the baseline, it looked like a reload, and FTL kept writing to the old database.
        before = 0

        async def baselined() -> bool:
            nonlocal before
            before = await self.gravity_updated()
            return before != 0

        await self._wait_until(baselined)

        async def reloaded() -> bool:
            return await self.gravity_updated() != before

        try:
            async with self._http.stream(
                "POST", "/api/action/gravity", headers=self._headers(), timeout=timeout
            ) as resp:
                if resp.status_code >= 400:
                    raise PiholeError(f"{self.name}: gravity failed with HTTP {resp.status_code}")
                tail: list[str] = []
                async for line in resp.aiter_lines():
                    tail = [*tail[-4:], line]
        except httpx.TransportError as err:
            # The stream broke (FTL restarted?) but gravity itself may still be running, and
            # writes made before it swaps its database in are lost. Wait for it either way.
            if await self._wait_until(reloaded):
                return
            raise PiholeError(
                f"{self.name}: gravity did not finish ({type(err).__name__})"
            ) from err
        if any("[✗]" in line or "Error" in line for line in tail):
            raise PiholeError(f"{self.name}: gravity failed: {tail[-1].strip()}")
        # The stream ends before FTL loads the new database (about 0.6 s on 2025.04.0), and a
        # write in that gap gets a 2xx but is lost. last_update changes once FTL has loaded it.
        if not await self._wait_until(reloaded):
            raise PiholeError(f"{self.name}: gravity finished but the new lists weren't loaded")


ClientFactory = Callable[[InstanceConfig], PiholeClient]
