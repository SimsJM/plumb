import asyncio

import pytest
from fakes import FakePihole, bl, dom, fake_factory, make_config
from fastapi.testclient import TestClient

from plumb.config import NotificationEvents, NotificationsConfig
from plumb.history import HistoryStore
from plumb.items import Item, Setting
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


async def test_rejected_password_is_login_failed_not_unreachable(env):
    runner, fakes, sent = env
    await runner.check()
    fakes["ph1"].login_fails = True
    result = await runner.check()
    assert result.statuses == {"ph1": "login_failed", "ph2": "stale", "ph3": "stale"}
    fakes["ph1"].login_fails = False
    fakes["ph2"].login_fails = True
    assert (await runner.check()).statuses["ph2"] == "login_failed"
    assert sent == [
        "Plumb: ph1 rejected Plumb's password",
        "Plumb: ph1 is reachable again",
        "Plumb: ph2 rejected Plumb's password",
    ]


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


# -- Auto-revert -----------------------------------------------------------------------


def auto_runner(tmp_path, fakes, auto=("ph2",), events=None):
    cfg = make_config(tmp_path, replicas=("ph2", "ph3"))
    for rep in cfg.replicas:
        rep.auto_revert = rep.name in auto
    sent = []
    notify_cfg = NotificationsConfig(urls=["json://x"], events=events or NotificationEvents())
    notifier = Notifier(notify_cfg, None, send=lambda t, b: sent.append((t, b)))
    return Runner(cfg, HistoryStore(tmp_path / "h.db"), notifier, fake_factory(fakes)), sent


def writes(fake):
    return [c for c in fake.calls if c[0] in ("create", "update", "delete")]


@pytest.fixture
def fakes():
    return {n: FakePihole(n) for n in ("ph1", "ph2", "ph3")}


async def test_auto_revert_reverts_plain_drift_with_actor_auto(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(bl("a"), dom("x.com"))
    result = await runner.check()
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("a", "block"))
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact"))
    entries = runner.history.list()
    assert len(entries) == 2
    assert {(e.actor, e.action, e.instance, e.ok) for e in entries} == {
        ("auto", "revert", "ph2", True)
    }
    assert result.statuses["ph2"] in ("ok", "rebuilding")
    assert result.drift["ph2"] == []
    await runner.wait_for_gravity()
    assert ("gravity",) in fakes["ph2"].calls  # as for a manual Revert
    titles = [t for t, _ in sent]
    # no drift_found for ph2: Auto-revert cleared it in the same cycle
    assert sorted(titles) == ["Plumb: ph2 was Auto-reverted", "Plumb: ph3 has Drift"]
    body = dict(sent)["Plumb: ph2 was Auto-reverted"]
    assert "Reverted 2: a · block, x.com · deny exact" in body


async def test_auto_revert_leaves_conflicts_alone(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes, auto=("ph2", "ph3"))
    fakes["ph1"].put(bl("a"))
    fakes["ph2"].put(bl("a", comment="two"))
    fakes["ph3"].put(bl("a", comment="three"))
    result = await runner.check()
    assert writes(fakes["ph2"]) == [] and writes(fakes["ph3"]) == []
    assert result.drift["ph2"][0].conflict and result.statuses["ph2"] == "drift"
    assert all("Auto-revert" not in t for t, _ in sent)


async def test_auto_revert_leaves_a_replica_that_isnt_opted_in(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes, auto=())
    fakes["ph1"].put(bl("a"))
    result = await runner.check()
    assert writes(fakes["ph2"]) == [] and writes(fakes["ph3"]) == []
    assert result.statuses["ph2"] == "drift" and runner.history.count() == 0


async def test_auto_revert_never_writes_when_the_primary_is_stale(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes)
    await runner.check()
    fakes["ph1"].unreachable = True
    fakes["ph2"].put(bl("extra"))
    result = await runner.check()
    assert result.statuses["ph2"] == "stale"
    assert writes(fakes["ph2"]) == [] and runner.history.count() == 0


async def test_auto_revert_skips_a_mass_delete_and_notifies_once(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(bl("keep"), dom("x.com"))
    fakes["ph2"].put(bl("keep"), *[bl(f"x{i}") for i in range(5)])
    result = await runner.check()
    assert all(fakes["ph2"].get(Setting.BLOCKLISTS, (f"x{i}", "block")) for i in range(5))
    assert not any(c[0] == "delete" for c in fakes["ph2"].calls)
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact"))  # other settings go on
    assert len(result.drift["ph2"]) == 5
    body = dict(sent)["Plumb: ph2 was Auto-reverted"]
    assert "Auto-revert skipped" in body and "would delete 5 blocklists from ph2" in body
    sent.clear()
    await runner.check()
    assert sent == [] and not any(c[0] == "delete" for c in fakes["ph2"].calls)


async def test_auto_revert_drift_that_comes_back_stops_after_one_retry(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(bl("a"))
    for _ in range(2):
        await runner.check()  # an Auto-revert, then one retry
        assert fakes["ph2"].get(Setting.BLOCKLISTS, ("a", "block"))
        fakes["ph2"].remove(bl("a"))  # something else keeps writing to ph2
    sent.clear()
    result = await runner.check()
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("a", "block")) is None
    assert len(writes(fakes["ph2"])) == 2 and result.drift["ph2"]
    body = dict(sent)["Plumb: ph2 was Auto-reverted"]
    assert "keeps coming back" in body and "A Drift keeps coming back after a Revert" in body
    assert "couldn't write" not in body  # each write succeeded; Plumb's own gravity is no excuse
    sent.clear()
    await runner.check()
    assert sent == [] and len(writes(fakes["ph2"])) == 2  # told once, no third write
    fakes["ph1"].put(bl("a", comment="new"))  # the Drift changed, so Auto-revert tries again
    await runner.check()
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("a", "block")).fields["comment"] == "new"


async def test_auto_revert_after_restart_reverts_only_plain_drift_once(tmp_path, fakes):
    """Plumb Checks on startup; a fast restart must never cause extra or destructive writes."""
    first, _ = auto_runner(tmp_path, fakes, auto=("ph2", "ph3"))
    await first.check()
    fakes["ph1"].put(bl("plain"), bl("c"))
    fakes["ph2"].put(bl("c", comment="two"))
    fakes["ph3"].put(bl("c", comment="three"))  # a Conflict on c

    restarted, sent = auto_runner(tmp_path, fakes, auto=("ph2", "ph3"))
    result = await restarted.check()
    for name in ("ph2", "ph3"):
        assert writes(fakes[name]) == [("create", Setting.BLOCKLISTS, ("plain", "block"))]
        assert [d.key for d in result.drift[name]] == [("c", "block")]
    assert "Plumb: Auto-revert on 2 Replicas" in [t for t, _ in sent]

    again, _ = auto_runner(tmp_path, fakes, auto=("ph2", "ph3"))  # restart again
    await again.check()
    await again.check()
    assert len(writes(fakes["ph2"])) == 1 and len(writes(fakes["ph3"])) == 1  # idempotent
    assert again.history.count() == 2


async def test_auto_revert_after_restart_with_an_empty_primary_deletes_nothing(tmp_path, fakes):
    fakes["ph2"].put(*[bl(f"x{i}") for i in range(6)])  # the Primary came back reset
    runner, _ = auto_runner(tmp_path, fakes)
    await runner.check()
    assert writes(fakes["ph2"]) == []
    assert len(fakes["ph2"].state[Setting.BLOCKLISTS]) == 6


async def test_undo_of_an_auto_entry_works_and_is_not_reverted_again(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dom("x.com"))
    await runner.check()
    (entry,) = runner.history.list()
    assert entry.actor == "auto"
    result = await runner.undo(entry.id, "admin")
    assert result.ok
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) is None
    assert runner.latest.statuses["ph2"] == "drift"  # left for a person, not reverted again
    await runner.check()
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) is None
    assert [e.action for e in runner.history.list()] == ["undo", "revert"]


async def test_auto_reverted_event_can_be_switched_off(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes, events=NotificationEvents(auto_reverted=False))
    fakes["ph1"].put(bl("a"))
    await runner.check()
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("a", "block"))  # still Reverted
    assert [t for t, _ in sent] == ["Plumb: ph3 has Drift"]


# -- Auto-revert hardening (task 20b) --------------------------------------------------


def dns(n: int) -> Item:
    return Item(Setting.LOCAL_DNS, (f"10.0.0.{n}", f"h{n}.lan"), {})


async def test_auto_revert_undo_hold_survives_a_restart(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dom("x.com"))
    await runner.check()
    await runner.undo(runner.history.list()[0].id, "admin")
    restarted, _ = auto_runner(tmp_path, fakes)
    await restarted.check()
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) is None
    assert len(writes(fakes["ph2"])) == 2  # the Auto-revert and the Undo, nothing since


async def test_auto_revert_loop_stays_stopped_after_a_restart(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dom("x.com"))
    for _ in range(3):  # an Auto-revert, a retry, then told once
        await runner.check()
        fakes["ph2"].remove(dom("x.com"))
    assert "keeps coming back" in dict(sent)["Plumb: ph2 was Auto-reverted"]
    restarted, sent = auto_runner(tmp_path, fakes)
    await restarted.check()
    assert len(writes(fakes["ph2"])) == 2 and sent == []


async def test_removing_or_promoting_a_replica_clears_its_auto_revert_state(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes, auto=("ph2", "ph3"))
    fakes["ph1"].put(dom("x.com"))
    await runner.check()
    assert {("ph1", "primary"), ("ph2", "replica"), ("ph3", "replica")} <= set(
        runner.history.load_auto_revert()
    )
    ph1, ph2, ph3 = runner.cfg.instances
    await runner.replace_instances(lambda _: [ph1, ph3], lambda _: None)
    assert ("ph2", "replica") not in runner.history.load_auto_revert()
    await runner.replace_instances(
        lambda _: [ph3.model_copy(update={"auto_revert": False}), ph1], print
    )
    rows = set(runner.history.load_auto_revert())
    assert ("ph3", "replica") not in rows and ("ph1", "primary") not in rows


async def test_primary_wipe_holds_deletions_across_checks_and_restarts(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dns(1), dns(2), dns(3))
    fakes["ph2"].put(dns(1), dns(2), dns(3))
    await runner.check()  # the baseline: 3
    for n in (1, 2, 3):
        fakes["ph1"].remove(dns(n))
    fakes["ph1"].put(dom("x.com"))  # creates still go ahead
    sent.clear()
    await runner.check()
    assert not any(c[0] == "delete" for c in fakes["ph2"].calls)
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact"))
    body = dict(sent)["Plumb: ph2 was Auto-reverted"]
    assert (
        "The Primary's local dns records dropped from 3 to 0 since the last Check. Auto-revert "
        "won't delete local dns records on Replicas until you Revert them yourself or the "
        "Primary recovers." in body
    )
    sent.clear()
    await runner.check()
    restarted, restarted_sent = auto_runner(tmp_path, fakes)
    await restarted.check()
    assert sent == [] and restarted_sent == []
    assert not any(c[0] == "delete" for c in fakes["ph2"].calls)
    assert len(fakes["ph2"].state[Setting.LOCAL_DNS]) == 3


async def test_primary_losing_over_half_is_held_and_losing_one_is_not(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    lists = [bl(f"l{i}") for i in range(20)]
    fakes["ph1"].put(*lists)
    fakes["ph2"].put(*lists)
    await runner.check()
    fakes["ph1"].remove(lists[0])  # 20 -> 19: an ordinary edit
    await runner.check()
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("l0", "block")) is None
    for item in lists[1:12]:  # 19 -> 8
        fakes["ph1"].remove(item)
    sent.clear()
    await runner.check()
    assert len(fakes["ph2"].state[Setting.BLOCKLISTS]) == 19
    body = dict(sent)["Plumb: ph2 was Auto-reverted"]
    assert "blocklists dropped from 19 to 8" in body and "would delete" not in body


async def test_primary_drop_hold_clears_when_the_primary_recovers(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dns(1), dns(2), dns(3))
    fakes["ph2"].put(dns(1), dns(2), dns(3))
    await runner.check()
    for n in (1, 2, 3):
        fakes["ph1"].remove(dns(n))
    await runner.check()  # held
    fakes["ph1"].put(dns(1), dns(2))  # 2 is over half of 3
    await runner.check()
    assert set(fakes["ph2"].state[Setting.LOCAL_DNS]) == {dns(1).key, dns(2).key}


async def test_primary_drop_hold_clears_when_a_person_reverts(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dns(1), dns(2), dns(3))
    fakes["ph2"].put(dns(1), dns(2), dns(3))
    await runner.check()
    for n in (1, 2, 3):
        fakes["ph1"].remove(dns(n))
    await runner.check()  # held
    await runner.apply("revert", "ph2", [(Setting.LOCAL_DNS, dns(1).key)], "admin")
    assert fakes["ph2"].state[Setting.LOCAL_DNS] == {}  # the rest went with the next Check


async def test_auto_revert_waits_while_the_primary_just_restarted(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].uptime = 30
    fakes["ph1"].put(bl("a"))
    await runner.check()
    assert writes(fakes["ph2"]) == []
    assert all("Auto-revert" not in t for t, _ in sent)
    fakes["ph1"].uptime = 200
    await runner.check()
    assert fakes["ph2"].get(Setting.BLOCKLISTS, ("a", "block"))


async def test_first_check_without_a_baseline_uses_only_the_stateless_guard(tmp_path, fakes):
    runner, _ = auto_runner(tmp_path, fakes)
    fakes["ph2"].put(dns(1), dns(2), dns(3))  # under 5, so the stateless guard allows it
    await runner.check()
    assert fakes["ph2"].state[Setting.LOCAL_DNS] == {}


async def test_auto_revert_write_that_keeps_failing_is_reported_not_called_a_loop(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dns(1))
    fakes["ph2"].fail_on = {dns(1).key}
    fakes["ph2"].fail_error = "HTTP 403 Forbidden"
    bodies = []
    for _ in range(4):
        sent.clear()
        await runner.check()
        bodies.append(dict(sent).get("Plumb: ph2 was Auto-reverted", ""))
    assert len(writes(fakes["ph2"])) == 2  # stopped after 2 failed writes
    assert bodies[0] == "" and bodies[2:] == ["", ""]
    assert bodies[1] == (
        "ph2: Auto-revert couldn't write h1.lan → 10.0.0.1 to ph2: HTTP 403 Forbidden. "
        "See Troubleshooting: “Reverting a local DNS or CNAME record fails with a permissions "
        "error”."
    )
    assert all("keeps coming back" not in b for b in bodies)


async def test_drift_back_after_pihole_ran_gravity_itself_is_retried_free(tmp_path, fakes):
    runner, sent = auto_runner(tmp_path, fakes)
    fakes["ph1"].put(dom("x.com"))
    await runner.check()
    for _ in range(2):  # Pi-hole's weekly gravity swapped in a database without the write
        fakes["ph2"].remove(dom("x.com"))
        fakes["ph2"].gravity_stamp += 1
        await runner.check()
    assert len(writes(fakes["ph2"])) == 3
    fakes["ph2"].remove(dom("x.com"))  # no gravity this time: counts as before
    await runner.check()
    assert len(writes(fakes["ph2"])) == 4
    fakes["ph2"].remove(dom("x.com"))
    sent.clear()
    await runner.check()
    assert len(writes(fakes["ph2"])) == 4
    assert "keeps coming back" in dict(sent)["Plumb: ph2 was Auto-reverted"]


async def test_auto_revert_waits_for_a_gravity_plumb_started(tmp_path, fakes, monkeypatch):
    runner, _ = auto_runner(tmp_path, fakes)
    release = asyncio.Event()
    run_gravity = FakePihole.run_gravity

    async def slow_gravity(self, timeout=600):
        await release.wait()
        await run_gravity(self, timeout)

    monkeypatch.setattr(FakePihole, "run_gravity", slow_gravity)
    fakes["ph1"].put(bl("a"))
    assert (await runner.check()).statuses["ph2"] == "rebuilding"
    fakes["ph1"].put(dom("x.com"))
    second = asyncio.create_task(runner.check())
    await asyncio.sleep(0.05)
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) is None  # held back
    release.set()
    result = await second
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact"))
    assert result.statuses["ph2"] == "ok" and result.drift["ph2"] == []
    calls = fakes["ph2"].calls
    assert calls.index(("gravity",)) < calls.index(("create", Setting.DOMAINS, dom("x.com").key))


async def test_two_instance_edits_at_once_both_survive(tmp_path):
    cfg = make_config(tmp_path, replicas=("ph2",))
    fakes = {n: FakePihole(n) for n in ("ph1", "ph2", "ph3", "ph4")}
    runner = Runner(
        cfg,
        HistoryStore(tmp_path / "h.db"),
        Notifier(NotificationsConfig(), None),
        fake_factory(fakes),
    )
    base = cfg.replicas[0]
    saved = []
    await asyncio.gather(
        *(
            runner.replace_instances(
                lambda cur, n=name: [*cur, base.model_copy(update={"name": n})], saved.append
            )
            for name in ("ph3", "ph4")
        )
    )
    assert [i.name for i in runner.cfg.instances] == ["ph1", "ph2", "ph3", "ph4"]
    assert [i.name for i in saved[-1]] == ["ph1", "ph2", "ph3", "ph4"]
