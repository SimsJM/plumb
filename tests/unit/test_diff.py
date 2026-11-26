import random

from plumb.diff import DriftKind, compare, fingerprint, mark_conflicts
from plumb.items import Item, Setting, empty_snapshot


def bl(url, comment="", groups=("Default",), enabled=True):
    return Item(
        Setting.BLOCKLISTS,
        (url, "block"),
        {"enabled": enabled, "comment": comment, "groups": list(groups)},
    )


def snap(*items):
    s = empty_snapshot()
    for i in items:
        s[i.setting][i.key] = i
    return s


def test_identical_snapshots_have_no_drift():
    assert compare(snap(bl("a")), "r1", snap(bl("a"))) == []


def test_missing_extra_changed():
    drift = compare(snap(bl("a"), bl("b")), "r1", snap(bl("b", enabled=False), bl("c")))
    kinds = {d.key[0]: d.kind for d in drift}
    assert kinds == {"a": DriftKind.MISSING, "b": DriftKind.CHANGED, "c": DriftKind.EXTRA}
    missing = next(d for d in drift if d.key[0] == "a")
    assert missing.replica_state is None and missing.primary_state == bl("a")


def test_groups_only_and_comment_only_changes():
    assert compare(snap(bl("a")), "r", snap(bl("a", groups=("kids",))))[0].kind == "changed"
    assert compare(snap(bl("a")), "r", snap(bl("a", comment="x")))[0].kind == "changed"


def test_order_is_by_setting_then_key():
    g = Item(Setting.GROUPS, ("kids",), {"enabled": True, "comment": ""})
    drift = compare(snap(), "r", snap(g, bl("b"), bl("a")))
    assert [(d.setting, d.key[0]) for d in drift] == [
        (Setting.BLOCKLISTS, "a"),
        (Setting.BLOCKLISTS, "b"),
        (Setting.GROUPS, "kids"),
    ]


def test_agreeing_replicas_are_not_a_conflict():
    p = snap()
    out = mark_conflicts(
        {"r1": compare(p, "r1", snap(bl("x"))), "r2": compare(p, "r2", snap(bl("x")))}
    )
    assert not any(d.conflict for ds in out.values() for d in ds)


def test_different_replica_states_are_a_conflict():
    p = snap()
    out = mark_conflicts(
        {
            "r1": compare(p, "r1", snap(bl("x"))),
            "r2": compare(p, "r2", snap(bl("x", comment="other"))),
        }
    )
    assert all(d.conflict for ds in out.values() for d in ds)


def test_missing_vs_changed_is_a_conflict():
    p = snap(bl("x"))
    out = mark_conflicts(
        {"r1": compare(p, "r1", snap()), "r2": compare(p, "r2", snap(bl("x", enabled=False)))}
    )
    assert out["r1"][0].conflict and out["r2"][0].conflict


def test_single_replica_never_conflicts_and_input_not_mutated():
    original = {"r1": compare(snap(bl("x")), "r1", snap())}
    out = mark_conflicts(original)
    assert not out["r1"][0].conflict
    assert out is not original


def test_fingerprint_stable_and_empty():
    drift = compare(snap(bl("a"), bl("b")), "r", snap(bl("c"), bl("d")))
    shuffled = drift[:]
    random.Random(1).shuffle(shuffled)
    assert fingerprint(drift) == fingerprint(shuffled) != ""
    assert fingerprint([]) == ""
