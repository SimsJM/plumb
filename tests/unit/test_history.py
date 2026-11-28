import sqlite3
from datetime import UTC, datetime, timedelta

from plumb.history import SCHEMA, HistoryEntry, HistoryStore, InstanceState
from plumb.items import Item, Setting

T0 = datetime(2026, 11, 1, tzinfo=UTC)
ITEM = Item(
    Setting.DOMAINS,
    ("x.com", "deny", "exact"),
    {"enabled": True, "comment": "", "groups": ["Default"]},
)


def entry(i=0, **kw):
    base = dict(
        id=None,
        at=T0 + timedelta(minutes=i),
        actor="admin",
        action="revert",
        instance="ph2",
        setting=Setting.DOMAINS,
        item_key=ITEM.key,
        before=None,
        after=ITEM,
        undo_of=None,
        ok=True,
        error=None,
    )
    return HistoryEntry(**{**base, **kw})


def test_upgraded_database_gets_the_item_index(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(SCHEMA.replace("CREATE INDEX IF NOT EXISTS history_item", "-- "))
    old.close()
    store = HistoryStore(path)
    names = {r[1] for r in store._db.execute("PRAGMA index_list(history)")}
    assert "history_item" in names


def test_record_get_round_trip(tmp_path):
    store = HistoryStore(tmp_path / "sub" / "h.db")
    first = store.record(entry())
    second = store.record(
        entry(1, action="undo", before=ITEM, after=None, undo_of=first, ok=False, error="boom")
    )
    got = store.get(second)
    assert got.before == ITEM and got.after is None and got.undo_of == first
    assert got.item_key == ITEM.key and isinstance(got.item_key, tuple)
    assert got.ok is False and got.error == "boom" and got.at == T0 + timedelta(minutes=1)
    assert store.get(999) is None


def test_list_order_filters_pagination(tmp_path):
    store = HistoryStore(tmp_path / "h.db")
    for i in range(5):
        store.record(
            entry(i, instance="ph2" if i % 2 else "ph1", action="promote" if i == 4 else "revert")
        )
    assert [e.at.minute for e in store.list()] == [4, 3, 2, 1, 0]
    assert {e.instance for e in store.list(instance="ph2")} == {"ph2"}
    assert [e.action for e in store.list(action="promote")] == ["promote"]
    assert store.count(setting=Setting.BLOCKLISTS) == 0
    assert store.count(instance="ph1", action="revert") == 2
    assert [e.at.minute for e in store.list(limit=2, offset=2)] == [2, 1]
    assert store.count() == 5


def test_state_upsert_and_reopen(tmp_path):
    path = tmp_path / "h.db"
    store = HistoryStore(path)
    assert store.get_state("ph2") is None
    store.set_state(InstanceState("ph2", "drift", "abc", T0))
    store.set_state(InstanceState("ph2", "ok", "", None))
    store.record(entry())
    store.close()
    reopened = HistoryStore(path)
    assert reopened.get_state("ph2") == InstanceState("ph2", "ok", "", None)
    assert reopened.count() == 1


def test_auto_revert_state_is_saved_loaded_and_deleted(tmp_path):
    store = HistoryStore(tmp_path / "h.db")
    store.save_auto_revert("ph2", "replica", {"stamp": 3})
    store.save_auto_revert("ph1", "primary", {"counts": {"blocklists": 2}})
    store.save_auto_revert("ph2", "replica", {"stamp": 4})
    store.close()
    store = HistoryStore(tmp_path / "h.db")  # a restart
    assert store.load_auto_revert() == {
        ("ph2", "replica"): {"stamp": 4},
        ("ph1", "primary"): {"counts": {"blocklists": 2}},
    }
    store.save_auto_revert("ph2", "replica", None)
    assert list(store.load_auto_revert()) == [("ph1", "primary")]
