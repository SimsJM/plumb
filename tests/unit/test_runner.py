import asyncio

import pytest
from fakes import FakePihole, bl, dom, fake_factory, make_config
from fastapi.testclient import TestClient

from plumb.config import NotificationsConfig
from plumb.history import HistoryStore
from plumb.items import Setting
from plumb.main import create_app
from plumb.notify import Notifier
from plumb.runner import Runner


@pytest.fixture
def env(tmp_path):
    cfg = make_config(tmp_path, replicas=("ph2", "ph3"))
    fakes = {n: FakePihole(n) for n in ("ph1", "ph2", "ph3")}
    sent = []
    notifier = Notifier(
        NotificationsConfig(urls=["json://x"]), None, send=lambda t, b: sent.append(t)
    )
    runner = Runner(cfg, HistoryStore(tmp_path / "h.db"), notifier, fake_factory(fakes))
    return runner, fakes, sent


async def test_check_statuses_and_drift_found_once(env):
    runner, fakes, sent = env
    fakes["ph1"].put(bl("a"))
    fakes["ph3"].put(bl("a"))
    result = await runner.check()
    assert result.statuses == {"ph1": "ok", "ph2": "drift", "ph3": "ok"}
    assert [d.key for d in result.drift["ph2"]] == [("a", "block")]
    assert sent == ["Plumb: ph2 has Drift"]
    await runner.check()
    assert sent == ["Plumb: ph2 has Drift"]


async def test_three_replicas_drifting_give_one_drift_found(tmp_path):
    cfg = make_config(tmp_path, replicas=("ph2", "ph3", "ph4"))
    fakes = {n: FakePihole(n) for n in ("ph1", "ph2", "ph3", "ph4")}
    sent = []
    notifier = Notifier(
        NotificationsConfig(urls=["json://x"]), None, send=lambda t, b: sent.append(t)
    )
    runner = Runner(cfg, HistoryStore(tmp_path / "h.db"), notifier, fake_factory(fakes))
    fakes["ph1"].put(bl("a"))
    await runner.check()
    assert sent == ["Plumb: Drift on 3 Replicas"]


async def test_mixed_check_gives_one_found_and_one_cleared(env):
    runner, fakes, sent = env
    fakes["ph1"].put(bl("a"))
    fakes["ph2"].put(bl("a"))
    fakes["ph3"].put(bl("a"))
    fakes["ph1"].put(bl("a"))
    await runner.check()  # ph2 and ph3 are in step; nothing sent
    sent.clear()
    fakes["ph1"].put(bl("b"))  # both drift
    await runner.check()
    sent.clear()
    fakes["ph2"].put(bl("b"))  # ph2 cleared
    fakes["ph3"].put(bl("c"))  # ph3 drift changes
    await runner.check()
    assert sorted(sent) == ["Plumb: ph2 is in step", "Plumb: ph3 has Drift"]


async def test_unreachable_then_recovered(env):
    runner, fakes, sent = env
    await runner.check()
    fakes["ph2"].unreachable = True
    assert (await runner.check()).statuses["ph2"] == "unreachable"
    await runner.check()
    fakes["ph2"].unreachable = False
    await runner.check()
    assert sent == ["Plumb: ph2 is unreachable", "Plumb: ph2 is reachable again"]


async def test_primary_unreachable_makes_replicas_stale(env):
    runner, fakes, _ = env
    fakes["ph1"].put(bl("a"))
    await runner.check()
    fakes["ph1"].unreachable = True
    result = await runner.check()
    assert not result.primary_reachable
    assert result.statuses == {"ph1": "unreachable", "ph2": "stale", "ph3": "stale"}
    assert len(result.drift["ph2"]) == 1


async def test_revert_clears_drift_and_runs_gravity(env):
    runner, fakes, sent = env
    fakes["ph1"].put(bl("a"))
    fakes["ph3"].put(bl("a"))
    await runner.check()
    results = await runner.apply("revert", "ph2", [(Setting.BLOCKLISTS, ("a", "block"))], "admin")
    assert results[0].ok
    await runner.wait_for_gravity()
    assert ("gravity",) in fakes["ph2"].calls
    assert sent[-1] == "Plumb: ph2 is in step"
    assert runner.rebuilding == set()


async def test_revert_waits_for_a_running_gravity(env, monkeypatch):
    runner, fakes, _ = env
    fakes["ph1"].put(bl("a"), bl("b"))
    fakes["ph3"].put(bl("a"), bl("b"))
    await runner.check()
    release = asyncio.Event()
    run_gravity = FakePihole.run_gravity

    async def slow_gravity(self, timeout=600):
        await release.wait()
        await run_gravity(self, timeout)

    monkeypatch.setattr(FakePihole, "run_gravity", slow_gravity)
    await runner.apply("revert", "ph2", [(Setting.BLOCKLISTS, ("a", "block"))], "admin")
    second = asyncio.create_task(
        runner.apply("revert", "ph2", [(Setting.BLOCKLISTS, ("b", "block"))], "admin")
    )
    await asyncio.sleep(0.05)
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("b", "block")) is None  # held back
    release.set()
    assert (await second)[0].ok
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("b", "block")) is not None


async def test_gravity_failure_notifies(env):
    runner, fakes, sent = env
    fakes["ph1"].put(bl("a"))
    fakes["ph2"].gravity_error = "ph2: gravity failed"
    await runner.check()
    await runner.apply("revert", "ph2", [(Setting.BLOCKLISTS, ("a", "block"))], "admin")
    await runner.wait_for_gravity()
    assert "Plumb: ph2 gravity rebuild failed" in sent


async def test_checks_do_not_overlap(env):
    runner, fakes, _ = env
    fakes["ph1"].put(dom("x.com"))
    original = fakes["ph1"].snapshot
    active = 0
    peak = 0

    async def slow_snapshot():
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return await original()

    fakes["ph1"].snapshot = slow_snapshot
    await asyncio.gather(runner.check(), runner.check(), runner.check())
    assert peak == 1


def test_create_app_serves_healthz(env):
    runner, _, _ = env
    app = create_app(runner.cfg, runner=runner, start_scheduler=False)
    with TestClient(app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}


async def test_apply_all_reverts_every_replica_with_one_action(env):
    runner, fakes, _ = env
    fakes["ph1"].put(bl("a"))
    await runner.check()
    results = await runner.apply_all([(Setting.BLOCKLISTS, ("a", "block"))], "admin")
    assert list(results) == ["ph2", "ph3"] and all(r.ok for rs in results.values() for r in rs)
    assert runner.history.count() == 2  # one History entry per Replica, each its own Undo
    await runner.wait_for_gravity()
    assert all(fakes[n].get(Setting.BLOCKLISTS, ("a", "block")) for n in ("ph2", "ph3"))
    assert runner.latest.statuses == {"ph1": "ok", "ph2": "ok", "ph3": "ok"}


async def test_apply_all_unreachable_replica_does_not_stop_the_others(env):
    runner, fakes, _ = env
    fakes["ph1"].put(dom("x.com"))
    await runner.check()
    fakes["ph2"].unreachable = True
    results = await runner.apply_all([(Setting.DOMAINS, ("x.com", "deny", "exact"))], "admin")
    assert not results["ph2"][0].ok and "ph2" in results["ph2"][0].message
    assert results["ph3"][0].ok
    assert fakes["ph3"].get(Setting.DOMAINS, ("x.com", "deny", "exact"))


async def test_apply_all_guard_blocks_one_replica_only(env):
    runner, fakes, _ = env
    fakes["ph1"].put(bl("keep"))
    fakes["ph2"].put(bl("keep"), *[bl(f"x{i}") for i in range(5)])
    fakes["ph3"].put(
        bl("keep"), *[bl(f"x{i}") for i in range(5)], *[bl(f"y{i}") for i in range(20)]
    )
    await runner.check()
    sel = [(Setting.BLOCKLISTS, (f"x{i}", "block")) for i in range(5)]
    results = await runner.apply_all(sel, "admin")
    assert all(
        not r.ok and "would delete 5 blocklists from ph2" in r.message for r in results["ph2"]
    )
    assert not any(c[0] == "delete" for c in fakes["ph2"].calls)
    assert all(r.ok for r in results["ph3"])  # 5 of 26 is under half
    results = await runner.apply_all(sel, "admin", allow_mass_delete=True)
    assert all(r.ok for r in results["ph2"])
