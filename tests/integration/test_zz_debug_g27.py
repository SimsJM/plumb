"""[DEBUG-g27] temporary: does a write right after run_gravity that follows an FTL restart stick?"""

import asyncio
import logging

import pytest

from plumb.items import Item, Setting
from plumb.pihole import PiholeClient

pytestmark = pytest.mark.integration
log = logging.getLogger("plumb.debug")
HOST = Item(Setting.LOCAL_DNS, ("192.168.50.27", "g27host.lan"), {})
CN = Item(Setting.CNAMES, ("g27.lan",), {"target": "g27host.lan", "ttl": None})


async def test_debug_g27_write_after_restart_and_gravity(cfg):
    lost = []
    async with PiholeClient(cfg.replicas[0]) as ph:
        await ph.create(HOST)
    for i in range(10):
        d = Item(
            Setting.DOMAINS,
            (f"g27-{i}.example.com", "allow", "exact"),
            {"enabled": True, "comment": "", "groups": ["Default"]},
        )
        async with PiholeClient(cfg.replicas[0]) as ph:
            await (ph.create(CN) if i % 2 == 0 else ph.delete(CN))  # restarts FTL either way
            await ph.run_gravity()
            await ph.create(d)
            await asyncio.sleep(0.5)
            kept = d.key in (await ph.snapshot())[Setting.DOMAINS]
            log.warning("[DEBUG-g27] iteration %d kept=%s", i, kept)
            if not kept:
                lost.append(i)
            else:
                await ph.delete(d)
    async with PiholeClient(cfg.replicas[0]) as ph:
        await ph.delete(HOST)
    assert not lost, f"[DEBUG-g27] writes lost in iterations {lost}"
