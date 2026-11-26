import pytest
from fakes import FakePihole, bl, dom, fake_factory, make_config

from plumb.apply import apply_action, undo_entry
from plumb.diff import compare
from plumb.history import HistoryStore
from plumb.items import Setting

KEY = ("x.com", "deny", "exact")


@pytest.fixture
def env(tmp_path):
    cfg = make_config(tmp_path)
    fakes = {"ph1": FakePihole("ph1"), "ph2": FakePihole("ph2")}
    return cfg, fakes, HistoryStore(tmp_path / "h.db")


async def act(env, action):
    cfg, fakes, history = env
    drift = compare(await fakes["ph1"].snapshot(), "ph2", await fakes["ph2"].snapshot())
    seen = {(d.setting, d.key): d for d in drift}
    await apply_action(action, "ph2", list(seen), seen, cfg, history, fake_factory(fakes), "admin")
    return history.list()[0].id


async def undo(env, entry_id):
    cfg, fakes, history = env
    return await undo_entry(entry_id, cfg, history, fake_factory(fakes), "admin")


async def test_undo_revert_that_created(env):
    _, fakes, history = env
    fakes["ph1"].put(dom("x.com"))
    entry_id = await act(env, "revert")
    result, _ = await undo(env, entry_id)
    assert result.ok
    assert fakes["ph2"].get(Setting.DOMAINS, KEY) is None
    last = history.list()[0]
    assert last.action == "undo" and last.undo_of == entry_id


async def test_undo_revert_that_deleted(env):
    _, fakes, _ = env
    fakes["ph2"].put(bl("a"))
    entry_id = await act(env, "revert")
    result, gravity = await undo(env, entry_id)
    assert result.ok and fakes["ph2"].get(Setting.BLOCKLISTS, ("a", "block")) == bl("a")
    assert gravity == {"ph2"}


async def test_undo_update_restores_fields(env):
    _, fakes, _ = env
    fakes["ph1"].put(dom("x.com"))
    fakes["ph2"].put(dom("x.com", comment="old"))
    entry_id = await act(env, "revert")
    await undo(env, entry_id)
    assert fakes["ph2"].get(Setting.DOMAINS, KEY).fields["comment"] == "old"


async def test_guard_refuses_when_changed_since(env):
    _, fakes, history = env
    fakes["ph1"].put(dom("x.com"))
    entry_id = await act(env, "revert")
    fakes["ph2"].put(dom("x.com", comment="edited later"))
    calls_before = len(fakes["ph2"].calls)
    result, _ = await undo(env, entry_id)
    assert not result.ok and result.message == "changed since; review the current Drift instead"
    assert not [
        c for c in fakes["ph2"].calls[calls_before:] if c[0] in ("create", "update", "delete")
    ]
    assert history.count() == 1


async def test_undo_of_undo(env):
    _, fakes, history = env
    fakes["ph1"].put(dom("x.com"))
    first = await act(env, "revert")
    await undo(env, first)
    result, _ = await undo(env, history.list()[0].id)
    assert result.ok and fakes["ph2"].get(Setting.DOMAINS, KEY) == dom("x.com")


async def test_failed_entry_and_unknown_id(env):
    _, fakes, history = env
    fakes["ph1"].put(dom("x.com"))
    fakes["ph2"].fail_on = {KEY}
    entry_id = await act(env, "revert")
    result, _ = await undo(env, entry_id)
    assert not result.ok and "failed change" in result.message
    result, _ = await undo(env, 999)
    assert not result.ok and "not found" in result.message


async def test_undo_promote_writes_primary(env):
    _, fakes, _ = env
    fakes["ph2"].put(dom("x.com"))
    entry_id = await act(env, "promote")
    assert fakes["ph1"].get(Setting.DOMAINS, KEY) is not None
    result, _ = await undo(env, entry_id)
    assert result.ok and fakes["ph1"].get(Setting.DOMAINS, KEY) is None
