"""Revert, Promote and Undo: write selected Items, in a safe order, and record History."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from .config import AppConfig
from .diff import Drift, DriftKind, compare
from .history import HistoryEntry, HistoryStore
from .items import SETTING_LABELS, Item, Key, Setting, Snapshot
from .pihole import ClientFactory, InstanceUnreachable, PiholeClient, PiholeError

Selection = list[tuple[Setting, Key]]
Op = Literal["create", "update", "delete"]

MASS_DELETE_MIN = 5
MASS_DELETE_RULE = (
    "Plumb refuses a Revert that deletes more than half of a Replica's Items in a Shared "
    f"setting, when that is at least {MASS_DELETE_MIN} Items: it usually means the Primary "
    "was reset. Promote instead, or fix the Primary first."
)


class MassDelete(Exception):
    """A Revert would delete most of a Replica's Items in a Shared setting."""


def _counted(setting: Setting, key: Key) -> bool:
    return not (setting is Setting.GROUPS and key == ("Default",))  # every Pi-hole has it


def item_counts(snapshot: Snapshot) -> dict[Setting, int]:
    """Items per Shared setting, leaving out the Default group."""
    return {s: sum(_counted(s, k) for k in items) for s, items in snapshot.items()}


def mass_delete(counts: Mapping[Setting, int], drift: Iterable[Drift]) -> dict[Setting, int]:
    """Shared settings where these Extra Items are over half the Replica's Items, and >= 5."""
    extra = Counter(
        d.setting for d in drift if d.kind is DriftKind.EXTRA and _counted(d.setting, d.key)
    )
    return {s: n for s, n in extra.items() if n >= MASS_DELETE_MIN and n * 2 > counts.get(s, 0)}


def mass_delete_message(replica: str, hit: Mapping[Setting, int]) -> str:
    what = ", ".join(f"{n} {SETTING_LABELS[s].lower()}" for s, n in hit.items())
    return f"This Revert would delete {what} from {replica}. {MASS_DELETE_RULE}"


@dataclass
class ItemResult:
    setting: Setting
    key: Key
    ok: bool
    message: str
    entry_id: int | None = None  # the History entry this write made, so the UI can offer Undo


@dataclass
class _Write:
    setting: Setting
    key: Key
    op: Op
    before: Item | None
    desired: Item | None


def _op(current: Item | None, desired: Item | None) -> Op:
    if desired is None:
        return "delete"
    return "create" if current is None else "update"


def _order(writes: list[_Write]) -> list[_Write]:
    """Group creates/updates first, then every other Setting in enum order, group deletes last."""
    settings = list(Setting)

    def rank(w: _Write) -> tuple[int, int]:
        if w.setting is Setting.GROUPS:
            return (2, 0) if w.op == "delete" else (0, 0)
        return (1, settings.index(w.setting))

    return sorted(writes, key=rank)


def _missing_group(w: _Write, groups: set[str]) -> str | None:
    if w.desired is None:
        return None
    for name in w.desired.fields.get("groups", []):
        if name not in groups:
            return name
    return None


async def _execute(client: PiholeClient, w: _Write) -> None:
    if w.op == "delete":
        await client.delete(w.before)
    elif w.op == "create":
        await client.create(w.desired)
    else:
        await client.update(w.desired)


async def _landed(client: PiholeClient, w: _Write) -> bool:
    """Whether the Item is now as desired: a timeout can come after the Pi-hole made the change."""
    try:
        return (await client.snapshot())[w.setting].get(w.key) == w.desired
    except (InstanceUnreachable, PiholeError):
        return False


async def _run_writes(
    writes: list[_Write],
    client: PiholeClient,
    target: str,
    snapshot: Snapshot,
    history: HistoryStore,
    actor: str,
    action: str,
    undo_of: int | None = None,
) -> tuple[list[ItemResult], set[str]]:
    results: list[ItemResult] = []
    gravity: set[str] = set()
    groups = {k[0] for k in snapshot[Setting.GROUPS]}
    unreachable: str | None = None

    for w in _order(writes):
        if unreachable:
            results.append(ItemResult(w.setting, w.key, False, unreachable))
            continue
        missing = _missing_group(w, groups)
        if missing:
            verb = "promote" if action == "promote" else "revert"
            results.append(ItemResult(w.setting, w.key, False, f"{verb} group {missing} first"))
            continue
        error: str | None = None
        try:
            await _execute(client, w)
        except InstanceUnreachable as err:
            if not await _landed(client, w):
                reason = str(err).removeprefix(f"{target}: ")
                error = unreachable = f"{target} unreachable ({reason})"
        except PiholeError as err:
            error = str(err)
        if error is None and w.setting is Setting.GROUPS:
            if w.op == "delete":
                groups.discard(w.key[0])
            else:
                groups.add(w.key[0])
        entry_id = history.record(
            HistoryEntry(
                id=None,
                at=datetime.now(UTC),
                actor=actor,
                action=action,
                instance=target,
                setting=w.setting,
                item_key=w.key,
                before=w.before,
                after=w.desired,
                undo_of=undo_of,
                ok=error is None,
                error=error,
            )
        )
        if error is None and w.setting is Setting.BLOCKLISTS:
            gravity.add(target)
        results.append(
            ItemResult(w.setting, w.key, error is None, error or _done(action, target), entry_id)
        )
    return results, gravity


def _done(action: str, target: str) -> str:
    return {
        "revert": f"Reverted {target}",
        "promote": "Promoted to Primary",
        "undo": f"Undone on {target}",
    }[action]


async def apply_action(
    action: Literal["revert", "promote"],
    replica: str,
    selected: Selection,
    seen: dict[tuple[Setting, Key], Drift],
    cfg: AppConfig,
    history: HistoryStore,
    client_factory: ClientFactory,
    actor: str,
    allow_mass_delete: bool = False,
) -> tuple[list[ItemResult], set[str]]:
    """Raises MassDelete, before any write, for a mass-delete Revert not allowed."""
    target_name = replica if action == "revert" else cfg.primary.name
    try:
        async with (
            client_factory(cfg.primary) as primary,
            client_factory(cfg.instance(replica)) as rep,
        ):
            p_snap, r_snap = await primary.snapshot(), await rep.snapshot()
            fresh = {(d.setting, d.key): d for d in compare(p_snap, replica, r_snap)}
            target, t_snap = (rep, r_snap) if action == "revert" else (primary, p_snap)

            results: list[ItemResult] = []
            writes: list[_Write] = []
            for setting, key in selected:
                before_check = seen.get((setting, key))
                now = fresh.get((setting, key))
                if before_check is None:
                    results.append(
                        ItemResult(setting, key, False, "not in the last Check; run a Check")
                    )
                elif action == "promote" and before_check.conflict:
                    results.append(ItemResult(setting, key, False, "Conflict: revert only"))
                elif now is None:
                    results.append(ItemResult(setting, key, True, "already in step"))
                elif not now.same_as(before_check):
                    results.append(
                        ItemResult(setting, key, False, "changed since you looked; run a Check")
                    )
                else:
                    desired = now.primary_state if action == "revert" else now.replica_state
                    current = t_snap[setting].get(key)
                    writes.append(_Write(setting, key, _op(current, desired), current, desired))

            if action == "revert" and not allow_mass_delete:
                hit = mass_delete(item_counts(r_snap), [fresh[w.setting, w.key] for w in writes])
                if hit:
                    raise MassDelete(mass_delete_message(replica, hit))

            done, gravity = await _run_writes(
                writes, target, target_name, t_snap, history, actor, action
            )
            return results + done, gravity
    except (InstanceUnreachable, PiholeError) as err:
        return [ItemResult(s, k, False, str(err)) for s, k in selected], set()


async def undo_entry(
    entry_id: int,
    cfg: AppConfig,
    history: HistoryStore,
    client_factory: ClientFactory,
    actor: str,
) -> tuple[ItemResult, set[str]]:
    entry = history.get(entry_id)
    if entry is None:
        return ItemResult(Setting.GROUPS, (), False, "History entry not found"), set()
    if not entry.ok:
        return ItemResult(
            entry.setting, entry.item_key, False, "cannot undo a failed change"
        ), set()
    try:
        inst = cfg.instance(entry.instance)
    except KeyError:
        return ItemResult(
            entry.setting, entry.item_key, False, f"{entry.instance} is no longer configured"
        ), set()
    try:
        async with client_factory(inst) as client:
            snap = await client.snapshot()
            current = snap[entry.setting].get(entry.item_key)
            if current != entry.after:
                return ItemResult(
                    entry.setting,
                    entry.item_key,
                    False,
                    "It changed after this History entry. Review the current Drift instead.",
                ), set()
            write = _Write(
                entry.setting, entry.item_key, _op(current, entry.before), current, entry.before
            )
            results, gravity = await _run_writes(
                [write], client, inst.name, snap, history, actor, "undo", undo_of=entry_id
            )
            return results[0], gravity
    except (InstanceUnreachable, PiholeError) as err:
        return ItemResult(entry.setting, entry.item_key, False, str(err)), set()
