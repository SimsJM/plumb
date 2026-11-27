import pytest
from fakes import FakePihole, bl, dom, fake_factory, group, make_config

from plumb.apply import apply_action
from plumb.diff import compare, mark_conflicts
from plumb.history import HistoryStore
from plumb.items import Setting
from plumb.pihole import InstanceUnreachable


@pytest.fixture
def env(tmp_path):
    cfg = make_config(tmp_path, replicas=("ph2", "ph3"))
    fakes = {"ph1": FakePihole("ph1"), "ph2": FakePihole("ph2"), "ph3": FakePihole("ph3")}
    return cfg, fakes, HistoryStore(tmp_path / "h.db")


async def seen_for(fakes, replica="ph2"):
    p = await fakes["ph1"].snapshot()
    drift = {n: compare(p, n, await fakes[n].snapshot()) for n in ("ph2", "ph3")}
    return {(d.setting, d.key): d for d in mark_conflicts(drift)[replica]}


async def run(env, action, selected=None, replica="ph2"):
    cfg, fakes, history = env
    seen = await seen_for(fakes, replica)
    sel = selected if selected is not None else list(seen)
    return await apply_action(
        action, replica, sel, seen, cfg, history, fake_factory(fakes), "admin"
    )


async def test_revert_missing_extra_changed(env):
    _, fakes, history = env
    fakes["ph1"].put(bl("a"), bl("b"))
    fakes["ph2"].put(bl("b", comment="edited"), bl("c"))
    results, gravity = await run(env, "revert")
    assert all(r.ok for r in results), results
    assert fakes["ph2"].state[Setting.BLOCKLISTS] == fakes["ph1"].state[Setting.BLOCKLISTS]
    assert gravity == {"ph2"}
    assert {e.action for e in history.list()} == {"revert"} and history.count() == 3
    deleted = next(e for e in history.list() if e.item_key == ("c", "block"))
    assert deleted.before == bl("c") and deleted.after is None


async def test_promote_extra_to_primary(env):
    _, fakes, _ = env
    fakes["ph2"].put(dom("x.com"))
    results, gravity = await run(env, "promote")
    assert results[0].ok and results[0].message == "Promoted to Primary"
    assert fakes["ph1"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) == dom("x.com")
    assert gravity == set()


async def test_promote_conflict_refused(env):
    _, fakes, history = env
    fakes["ph2"].put(dom("x.com"))
    fakes["ph3"].put(dom("x.com", comment="different"))
    results, _ = await run(env, "promote")
    assert not results[0].ok and results[0].message == "Conflict: revert only"
    assert not any(c[0] in ("create", "update", "delete") for c in fakes["ph1"].calls)
    assert history.count() == 0


async def test_changed_since_you_looked_and_already_in_step(env):
    cfg, fakes, history = env
    fakes["ph2"].put(dom("x.com"), dom("y.com"))
    seen = await seen_for(fakes)
    fakes["ph2"].put(dom("x.com", comment="edited meanwhile"))
    fakes["ph2"].remove(dom("y.com"))
    results, _ = await apply_action(
        "revert", "ph2", list(seen), seen, cfg, history, fake_factory(fakes), "admin"
    )
    by_key = {r.key[0]: r for r in results}
    assert not by_key["x.com"].ok and "changed since you looked" in by_key["x.com"].message
    assert by_key["y.com"].ok and by_key["y.com"].message == "already in step"
    assert history.count() == 0


async def test_new_group_created_before_list_and_group_deletes_last(env):
    _, fakes, _ = env
    fakes["ph1"].put(group("kids"), bl("a", groups=("kids",)))
    fakes["ph2"].put(group("old"))
    results, _ = await run(env, "revert")
    assert all(r.ok for r in results), results
    writes = [c for c in fakes["ph2"].calls if c[0] in ("create", "update", "delete")]
    assert writes == [
        ("create", Setting.GROUPS, ("kids",)),
        ("create", Setting.BLOCKLISTS, ("a", "block")),
        ("delete", Setting.GROUPS, ("old",)),
    ]


async def test_missing_group_not_selected_fails_clearly(env):
    _, fakes, _ = env
    fakes["ph1"].put(group("kids"), bl("a", groups=("kids",)))
    results, _ = await run(env, "revert", selected=[(Setting.BLOCKLISTS, ("a", "block"))])
    assert not results[0].ok and results[0].message == "revert group kids first"


async def test_one_failure_does_not_stop_others(env):
    _, fakes, history = env
    fakes["ph1"].put(dom("x.com"), dom("y.com"))
    fakes["ph2"].fail_on = {("x.com", "deny", "exact")}
    results, _ = await run(env, "revert")
    by_key = {r.key[0]: r for r in results}
    assert not by_key["x.com"].ok and "rejected" in by_key["x.com"].message
    assert by_key["y.com"].ok
    failed = [e for e in history.list() if not e.ok]
    assert len(failed) == 1 and failed[0].error


async def test_unreachable_midway_fails_the_rest(env):
    _, fakes, history = env
    fakes["ph1"].put(dom("x.com"), dom("y.com"))
    original = fakes["ph2"].create

    async def create_then_die(item):
        await original(item)
        fakes["ph2"].unreachable = True

    fakes["ph2"].create = create_then_die
    results, _ = await run(env, "revert")
    assert [r.ok for r in results] == [True, False]
    assert results[1].message == "ph2 unreachable (ConnectError)"
    assert [e.ok for e in reversed(history.list())] == [True, False]  # the attempted one is kept


async def test_timeout_after_the_change_landed_counts_as_done(env):
    _, fakes, history = env
    fakes["ph2"].put(dom("x.com"), dom("y.com"))
    original = fakes["ph2"].delete
    calls = 0

    async def delete_then_time_out(item):
        nonlocal calls
        calls += 1
        await original(item)
        if calls == 1:  # the Pi-hole deletes it but the reply never arrives
            raise InstanceUnreachable("ph2: ReadTimeout")

    fakes["ph2"].delete = delete_then_time_out
    results, _ = await run(env, "revert")
    assert all(r.ok for r in results), results
    assert all(e.ok for e in history.list()) and history.count() == 2
    assert fakes["ph2"].state[Setting.DOMAINS] == {}


async def test_timeout_before_the_change_landed_fails_with_the_reason(env):
    _, fakes, history = env
    fakes["ph2"].put(dom("x.com"))

    async def time_out(item):
        raise InstanceUnreachable("ph2: ReadTimeout")

    fakes["ph2"].delete = time_out
    results, _ = await run(env, "revert")
    assert not results[0].ok and results[0].message == "ph2 unreachable (ReadTimeout)"
    assert history.list()[0].error == "ph2 unreachable (ReadTimeout)"


async def test_unreachable_at_start_fails_everything(env):
    _, fakes, _ = env
    fakes["ph1"].put(dom("x.com"))
    seen = await seen_for(fakes)
    fakes["ph1"].unreachable = True
    cfg, _, history = env
    results, gravity = await apply_action(
        "revert", "ph2", list(seen), seen, cfg, history, fake_factory(fakes), "admin"
    )
    assert [r.ok for r in results] == [False] and gravity == set()
