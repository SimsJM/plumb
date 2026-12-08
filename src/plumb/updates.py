"""Tells an install when a newer Plumb release is out on GitHub."""

from __future__ import annotations

import asyncio
import logging

import httpx

from . import __version__

log = logging.getLogger("plumb")
LATEST_RELEASE = "https://api.github.com/repos/SimsJM/plumb/releases/latest"
CHECK_EVERY_SECONDS = 24 * 60 * 60


def _parse(v: str) -> tuple[int, ...] | None:
    try:
        return tuple(int(p) for p in v.removeprefix("v").split("."))
    except ValueError:
        return None


def is_newer(tag: str, current: str = __version__) -> bool:
    new, old = _parse(tag), _parse(current)
    return bool(new and old and new > old)


async def latest_update(transport: httpx.AsyncBaseTransport | None = None) -> dict | None:
    """The newest release if it's newer than this install, else None. Never raises."""
    try:
        async with httpx.AsyncClient(transport=transport, timeout=10) as http:
            r = await http.get(LATEST_RELEASE, headers={"Accept": "application/vnd.github+json"})
            r.raise_for_status()
            release = r.json()
        tag, url = release["tag_name"], release["html_url"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as err:
        log.info("Couldn't check for a newer Plumb release: %s", err)
        return None
    return {"version": tag.removeprefix("v"), "url": url} if is_newer(tag) else None


async def watch_for_updates(state) -> None:
    """Keeps state.update current: the newer release, or None. check_for_updates can change on
    the Settings page, so it's read on every pass; while off, nothing is fetched."""
    while True:
        if state.cfg.check_for_updates:
            state.update = await latest_update()
            await asyncio.sleep(CHECK_EVERY_SECONDS)
        else:
            state.update = None
            await asyncio.sleep(60)
