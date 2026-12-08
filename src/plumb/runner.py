"""Ties the modules together: scheduled Checks, Apply and Undo under one lock, gravity."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from .apply import (
    ItemResult,
    MassDelete,
    Selection,
    apply_action,
    item_counts,
    mass_delete,
    mass_delete_message,
    undo_entry,
)
from .config import AppConfig, InstanceConfig
from .diff import (
    DOWN,
    CheckResult,
    Drift,
    DriftKind,
    Status,
    compare,
    fingerprint,
    mark_conflicts,
)
from .history import HistoryStore, InstanceState
from .items import SETTING_LABELS, Item, Key, Setting, identity, item_from_json, item_to_json
from .notify import Event, Notifier, drift_summary, transitions
from .pihole import ClientFactory, InstanceUnreachable, LoginFailed, PiholeClient, PiholeError

log = logging.getLogger(__name__)

AUTO_TRIES = 2  # an Auto-revert and one retry; Drift that comes back again waits for a person
WRITE_TRIES = 2  # failed Auto-revert writes of the same Drift before it waits for a person
PRIMARY_MIN_UPTIME = 120  # seconds; a Primary that just restarted may not show all its Items yet
LOOP_NOTE = (
    "keeps coming back after Auto-revert, so it's left as Drift. See Troubleshooting: "
    "“A Drift keeps coming back after a Revert”."
)
SUDO_NOTE = (
    " See Troubleshooting: “Reverting a local DNS or CNAME record fails with a permissions error”."
)
AUTH_ERROR = re.compile(r"HTTP 40[13]\b|forbidden|permission|unauthori[sz]ed|authentication", re.I)
# (Primary's state, Replica's state, Auto-reverts that wrote, Auto-reverts that failed) per Drift
Tries = dict[tuple[Setting, Key], tuple[Item | None, Item | None, int, int]]


class Runner:
    def __init__(
        self,
        cfg: AppConfig,
        history: HistoryStore,
        notifier: Notifier,
        client_factory: ClientFactory = PiholeClient,
    ):
        self.cfg = cfg
        self.history = history
        self.notifier = notifier
        self.client_factory = client_factory
        self.latest: CheckResult | None = None
        self.rebuilding: set[str] = set()
        self.item_counts: dict[str, dict[Setting, int]] = {}  # Replica -> its Items per setting
        self.config_writes: dict[str, bool | None] = {}  # Instance -> app_sudo answer, per Check
        self.pruned_at: datetime | None = None  # last History prune, so it runs once a day
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        # Auto-revert's state, kept in the store so a restart forgets no loop or held Undo
        self._auto_tries: dict[str, Tries] = {}  # Replica -> its Auto-reverted Drift
        self._auto_guarded: set[tuple[str, Setting]] = set()  # mass-deletes already notified
        self._stamps: dict[str, int] = {}  # Replica -> gravity stamp once Plumb's writes settled
        self._baseline: dict[Setting, int] = {}  # the Primary's Items from the last good Check
        self._held: set[Setting] = set()  # Shared settings where a Primary drop holds deletions
        self._saved: dict[tuple[str, str], dict | None] = {}
        self._load_auto()

    async def replace_instances(
        self,
        change: Callable[[list[InstanceConfig]], list[InstanceConfig]],
        save: Callable[[list[InstanceConfig]], None],
    ) -> CheckResult:
        """Managing Instances: save the new Primary (first) and Replicas, then Check them.

        change gets the current Instances under the lock, so two edits at once both survive.
        """
        async with self._lock:  # never mid-Check, mid-Revert or mid-Undo
            instances = change(self.cfg.instances)
            save(instances)
            self.cfg.primary, self.cfg.replicas = instances[0], instances[1:]
            self._load_auto()  # forgets Instances removed, renamed or made Primary
        return await self.check()

    # -- Auto-revert state -----------------------------------------------------------

    def _load_auto(self) -> None:
        primary = self.cfg.primary.name if self.cfg.primary else None
        replicas = {r.name for r in self.cfg.replicas}
        self._auto_tries, self._auto_guarded, self._stamps = {}, set(), {}
        self._baseline, self._held = {}, set()
        self._saved = self.history.load_auto_revert()
        for (name, role), state in list(self._saved.items()):
            if role == "primary" and name == primary:
                self._baseline = {Setting(s): n for s, n in state["counts"].items()}
                self._held = {Setting(s) for s in state["held"]}
            elif role == "replica" and name in replicas:
                self._auto_tries[name] = {
                    (Setting(s), tuple(k)): (item_from_json(p), item_from_json(r), n, f)
                    for s, k, p, r, n, f in state["tries"]
                }
                self._auto_guarded |= {(name, Setting(s)) for s in state["guarded"]}
                if state["stamp"] is not None:
                    self._stamps[name] = state["stamp"]
            else:
                self._save(name, role, None)

    def _save(self, name: str, role: str, state: dict | None) -> None:
        if self._saved.get((name, role)) != state:
            self.history.save_auto_revert(name, role, state)
            self._saved[name, role] = state

    def _save_replica(self, name: str) -> None:
        tries = [
            [s.value, list(k), item_to_json(p), item_to_json(r), n, f]
            for (s, k), (p, r, n, f) in self._auto_tries.get(name, {}).items()
        ]
        guarded = sorted(s.value for r, s in self._auto_guarded if r == name)
        self._save(
            name, "replica", {"tries": tries, "guarded": guarded, "stamp": self._stamps.get(name)}
        )

    def _save_primary(self) -> None:
        counts = {s.value: n for s, n in self._baseline.items()}
        held = sorted(s.value for s in self._held)
        state = {"counts": counts, "held": held} if counts else None
        self._save(self.cfg.primary.name, "primary", state)

    # -- Check -------------------------------------------------------------------

    async def check(self) -> CheckResult:
        async with self._lock:
            return await self._check()

    async def _snapshot(self, name: str):
        async with self.client_factory(self.cfg.instance(name)) as client:
            snap = await client.snapshot()
            try:
                self.config_writes[name] = await client.config_writes_allowed()
            except InstanceUnreachable:
                self.config_writes.pop(name, None)  # unknown: say nothing rather than guess
            return snap

    async def _check(self, auto: bool = True) -> CheckResult:
        now = datetime.now(UTC)
        primary = self.cfg.primary.name
        try:
            p_snap = await self._snapshot(primary)
        except (InstanceUnreachable, PiholeError) as err:
            log.warning("Check skipped: Primary %s", err)
            down: Status = "login_failed" if isinstance(err, LoginFailed) else "unreachable"
            prev_drift = self.latest.drift if self.latest else {}
            result = CheckResult(
                at=now,
                primary_reachable=False,
                statuses={primary: down, **{r.name: "stale" for r in self.cfg.replicas}},
                drift={r.name: prev_drift.get(r.name, []) for r in self.cfg.replicas},
            )
            self._record_state(primary, down, None, now, {})
            self.latest = result
            return result

        drift: dict[str, list[Drift]] = {}
        unreachable: dict[str, Status] = {}  # Replicas with no snapshot, and why
        for rep in self.cfg.replicas:
            try:
                r_snap = await self._snapshot(rep.name)
                drift[rep.name] = compare(p_snap, rep.name, r_snap)
                self.item_counts[rep.name] = item_counts(r_snap)
            except (InstanceUnreachable, PiholeError) as err:
                log.warning("Replica unreachable: %s", err)
                drift[rep.name] = []
                unreachable[rep.name] = (
                    "login_failed" if isinstance(err, LoginFailed) else "unreachable"
                )
        drift = mark_conflicts(drift)
        if auto and await self._auto_revert(item_counts(p_snap), drift, unreachable):
            return await self._check(auto=False)  # what's left after Auto-revert is the result

        statuses: dict[str, Status] = {primary: "ok"}
        for rep in self.cfg.replicas:
            if rep.name in unreachable:
                statuses[rep.name] = unreachable[rep.name]
            else:
                statuses[rep.name] = "drift" if drift[rep.name] else "ok"

        grouped: dict[Event, list[tuple[str, str]]] = {}
        self._record_state(primary, "ok", "", now, grouped)
        for rep in self.cfg.replicas:
            status = statuses[rep.name]
            fp = None if status in DOWN else fingerprint(drift[rep.name])
            self._record_state(rep.name, status, fp, now, grouped, drift[rep.name])
        for event, items in grouped.items():  # one notification per event type, not per Replica
            self.notifier.emit_grouped(event, items)

        for name in self.rebuilding:
            if statuses.get(name) in ("ok", "drift"):
                statuses[name] = "rebuilding"
        self.latest = CheckResult(now, True, statuses, drift)
        return self.latest

    def _primary_drop(self, counts: dict[Setting, int]) -> tuple[dict, set, list[str]]:
        """The Primary's baseline and held Shared settings after this Check, and a line per new
        hold. A held setting keeps its old baseline, or the next Check would see no drop."""
        baseline, held, started = dict(self._baseline), set(self._held), []
        for s, now in counts.items():
            before = baseline.get(s)
            if before is not None and s in held and now * 2 <= before:
                continue  # not recovered yet
            if before is not None and s not in held and now * 2 < before:
                held.add(s)
                label = SETTING_LABELS[s].lower()
                started.append(
                    f"The Primary's {label} dropped from {before} to {now} since the last Check. "
                    f"Auto-revert won't delete {label} on Replicas until you Revert them yourself "
                    "or the Primary recovers."
                )
                continue
            held.discard(s)
            baseline[s] = now
        return baseline, held, started

    async def _primary_settled(self) -> bool:
        try:
            async with self.client_factory(self.cfg.primary) as client:
                return await client.ftl_uptime() >= PRIMARY_MIN_UPTIME
        except (InstanceUnreachable, PiholeError):
            return False

    async def _read_stamp(self, name: str) -> int | None:
        try:
            async with self.client_factory(self.cfg.instance(name)) as client:
                return await client.gravity_updated()
        except (InstanceUnreachable, PiholeError):
            return None

    async def _auto_revert(
        self,
        p_counts: dict[Setting, int],
        drift: dict[str, list[Drift]],
        unreachable: dict[str, Status],
    ) -> bool:
        """Revert plain Drift on opted-in Replicas, under the lock. Returns whether it wrote."""
        names = [r.name for r in self.cfg.replicas if r.auto_revert]
        baseline, held, started = self._primary_drop(p_counts) if names else ({}, set(), [])
        plans = []
        for name in names:
            if name in unreachable:
                continue
            old = self._auto_tries.get(name, {})
            rows: list[tuple[Drift, int, int]] = []
            for d in drift[name]:
                if d.conflict:  # a person decides which Replica is right
                    continue
                prev = old.get((d.setting, d.key))
                same = prev and prev[:2] == (d.primary_state, d.replica_state)
                rows.append((d, *(prev[2:] if same else (0, 0))))

            stamp = external = None
            if any(1 <= n <= AUTO_TRIES for _, n, _ in rows):  # Drift back after a write
                await self.wait_for_gravity()  # Plumb's own gravity records its stamp when done
                stamp = await self._read_stamp(name)
                external = (
                    None not in (stamp, self._stamps.get(name)) and stamp != self._stamps[name]
                )

            tries: Tries = {}
            lines: list[str] = []
            todo: list[tuple[Drift, int, int]] = []
            for d, n, f in rows:
                if external and 1 <= n <= AUTO_TRIES:
                    n -= 1  # a gravity Plumb didn't start dropped the write, so it isn't a try
                tries[d.setting, d.key] = (d.primary_state, d.replica_state, n, f)
                if n < AUTO_TRIES and f < WRITE_TRIES:
                    if not (d.kind is DriftKind.EXTRA and d.setting in held):
                        todo.append((d, n, f))
                elif n == AUTO_TRIES:  # tell once, then stay quiet until it changes
                    lines.append(f"{identity(d.setting, d.key)} {LOOP_NOTE}")
                    tries[d.setting, d.key] = (d.primary_state, d.replica_state, n + 1, f)

            hit = mass_delete(self.item_counts.get(name, {}), [d for d, *_ in todo])
            for setting in hit:
                if (name, setting) not in self._auto_guarded:
                    lines.append(
                        "Auto-revert skipped. " + mass_delete_message(name, {setting: hit[setting]})
                    )
            todo = [t for t in todo if t[0].setting not in hit]
            plans.append((name, tries, set(hit), stamp, lines, todo))

        if any(p[-1] for p in plans) and not await self._primary_settled():
            log.info("Auto-revert waits: the Primary restarted under %ss ago", PRIMARY_MIN_UPTIME)
            return False  # the next Check tries again

        self._baseline, self._held = baseline, held
        if self.cfg.primary:
            self._save_primary()
        notes: list[tuple[str, str]] = []
        gravity: set[str] = set()
        wrote = False
        for name, tries, hit, stamp, lines, todo in plans:
            self._auto_tries[name] = tries  # Drift that cleared or changed starts again
            self._auto_guarded = {g for g in self._auto_guarded if g[0] != name}
            self._auto_guarded |= {(name, s) for s in hit}
            if stamp is not None:
                self._stamps[name] = stamp
            if todo:
                await self.wait_for_gravity()  # gravity drops writes made while it runs
                seen = {(d.setting, d.key): d for d, *_ in todo}
                try:
                    results, started_gravity = await apply_action(
                        "revert",
                        name,
                        list(seen),
                        seen,
                        self.cfg,
                        self.history,
                        self.client_factory,
                        "auto",
                    )
                except MassDelete as err:  # the Replica changed since its snapshot
                    results, started_gravity = [], set()
                    lines.append(f"Auto-revert skipped. {err}")
                wrote = True
                gravity |= started_gravity
                by_key = {(r.setting, r.key): r for r in results}
                for d, n, f in todo:
                    r = by_key.get((d.setting, d.key))
                    if r is None or r.ok:
                        n += 1
                    else:  # a failed write isn't another writer, so it isn't a try
                        f += 1
                        log.warning(
                            "Auto-revert of %s failed: %s", identity(d.setting, d.key), r.message
                        )
                        if f == WRITE_TRIES:  # tell once, quoting the error
                            error = r.message.removeprefix(f"{name}: ")
                            if AUTH_ERROR.search(error):
                                error += "." + SUDO_NOTE
                            item = identity(d.setting, d.key)
                            lines.append(f"Auto-revert couldn't write {item} to {name}: {error}")
                    tries[d.setting, d.key] = (d.primary_state, d.replica_state, n, f)
                done = [identity(r.setting, r.key) for r in results if r.ok]
                if done:
                    lines.insert(0, f"Reverted {len(done)}: {', '.join(done)}")
                if (
                    name not in started_gravity
                    and (now := await self._read_stamp(name)) is not None
                ):
                    self._stamps[name] = now  # Plumb's writes have settled
            self._save_replica(name)
            if lines:
                notes.append((name, "\n".join(lines)))
        if started:  # about the Primary, so told once, with the first opted-in Replica
            mine = dict(notes)
            mine[names[0]] = "\n".join([*started, *filter(None, [mine.get(names[0])])])
            notes = list(mine.items())
        self._start_gravity(gravity)
        if notes:
            self.notifier.emit_grouped("auto_reverted", notes)
        return wrote

    def _record_state(
        self,
        name: str,
        status: Status,
        fp: str | None,
        at: datetime,
        grouped: dict[Event, list[tuple[str, str]]],
        drift: list[Drift] | None = None,
    ) -> None:
        prev = self.history.get_state(name)
        if fp is None:  # unreachable: keep the last reachable fingerprint and time as the baseline
            fp = prev.drift_fingerprint if prev else ""
            at = prev.last_check_at if prev else None
        new = InstanceState(name, status, fp, at)
        for event in transitions(prev, new):
            if event in ("drift_found", "drift_cleared"):
                grouped.setdefault(event, []).append((name, drift_summary(drift or [])))
            elif event == "instance_unreachable":
                self.notifier.emit(
                    event, name, f"{name} didn't answer. Check that its API is reachable."
                )
            elif event == "login_failed":
                self.notifier.emit(
                    event,
                    name,
                    f"{name} rejected Plumb's app password, so it wasn't Checked. "
                    "Check the app password on the Pi-hole, then update it in Plumb.",
                )
            else:
                self.notifier.emit(event, name, f"{name} is answering again.")
        self.history.set_state(new)

    # -- Apply / Undo --------------------------------------------------------------

    async def apply(
        self,
        action,
        replica: str,
        selected: Selection,
        actor: str,
        allow_mass_delete: bool = False,
    ) -> list[ItemResult]:
        async with self._lock:
            await self.wait_for_gravity()  # gravity drops writes made while it runs
            seen = {
                (d.setting, d.key): d
                for d in (self.latest.drift.get(replica, []) if self.latest else [])
            }
            results, gravity = await apply_action(
                action,
                replica,
                selected,
                seen,
                self.cfg,
                self.history,
                self.client_factory,
                actor,
                allow_mass_delete,
            )
            if action == "revert":
                self._accept_primary(results)
        self._start_gravity(gravity)
        await self.check()
        return results

    async def apply_all(
        self, selected: Selection, actor: str, allow_mass_delete: bool = False
    ) -> dict[str, list[ItemResult]]:
        """Revert the same Items on every Replica that has them as Drift, in config order."""
        out: dict[str, list[ItemResult]] = {}
        gravity: set[str] = set()
        async with self._lock:
            await self.wait_for_gravity()  # gravity drops writes made while it runs
            for rep in self.cfg.replicas:
                drift = self.latest.drift.get(rep.name, []) if self.latest else []
                seen = {(d.setting, d.key): d for d in drift}
                mine = [sel for sel in selected if sel in seen]
                if not mine:
                    continue
                try:  # one Replica's failure (guard, unreachable) never stops the others
                    out[rep.name], names = await apply_action(
                        "revert",
                        rep.name,
                        mine,
                        seen,
                        self.cfg,
                        self.history,
                        self.client_factory,
                        actor,
                        allow_mass_delete,
                    )
                    gravity |= names
                    self._accept_primary(out[rep.name])
                except MassDelete as err:
                    out[rep.name] = [ItemResult(s, k, False, str(err)) for s, k in mine]
        self._start_gravity(gravity)
        await self.check()
        return out

    def _accept_primary(self, results: list[ItemResult]) -> None:
        """A person's Revert accepts the Primary's new state: lift a drop hold in that setting,
        and the next Check takes the current count as the baseline."""
        accepted = {r.setting for r in results if r.ok and r.entry_id is not None} & self._held
        if accepted:
            self._held -= accepted
            for s in accepted:
                self._baseline.pop(s, None)
            self._save_primary()

    async def undo(self, entry_id: int, actor: str) -> ItemResult:
        async with self._lock:
            await self.wait_for_gravity()  # gravity drops writes made while it runs
            result, gravity = await undo_entry(
                entry_id, self.cfg, self.history, self.client_factory, actor
            )
            entry = self.history.get(entry_id)
            if result.ok and entry and entry.instance != self.cfg.primary.name:
                # a person put this back on purpose, so Auto-revert leaves it as Drift
                tries = self._auto_tries.setdefault(entry.instance, {})
                hold = (entry.after, entry.before, AUTO_TRIES + 1, 0)
                tries[entry.setting, entry.item_key] = hold
                self._save_replica(entry.instance)
        self._start_gravity(gravity)
        await self.check()
        return result

    # -- gravity ---------------------------------------------------------------------

    def _start_gravity(self, names: set[str]) -> None:
        for name in names:
            if name in self.rebuilding:
                continue
            self.rebuilding.add(name)
            task = asyncio.create_task(self._gravity(name))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _gravity(self, name: str) -> None:
        try:
            async with self.client_factory(self.cfg.instance(name)) as client:
                try:
                    await client.run_gravity()
                finally:  # so Plumb's own gravity never looks like one Pi-hole ran itself
                    if name in self._auto_tries:
                        with contextlib.suppress(InstanceUnreachable, PiholeError):
                            self._stamps[name] = await client.gravity_updated()
                        self._save_replica(name)
        except (InstanceUnreachable, PiholeError) as err:
            self.notifier.emit("gravity_failed", name, str(err))
        finally:
            self.rebuilding.discard(name)
            if self.latest and self.latest.statuses.get(name) == "rebuilding":
                self.latest.statuses[name] = "drift" if self.latest.drift.get(name) else "ok"

    async def wait_for_gravity(self) -> None:
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    # -- schedule ----------------------------------------------------------------------

    def prune_history(self, now: datetime | None = None) -> int:
        """Delete History older than history_retention_days, at most once a day."""
        days = self.cfg.history_retention_days
        now = now or datetime.now(UTC)
        if not days or (self.pruned_at and now - self.pruned_at < timedelta(days=1)):
            return 0
        self.pruned_at = now
        n = self.history.prune(now - timedelta(days=days))
        if n:
            log.info("Deleted %d History rows older than %d days", n, days)
        return n

    async def run_forever(self) -> None:
        while True:
            try:
                if self.cfg.primary is not None:  # nothing to Check until Setup is finished
                    await self.check()
                self.prune_history()
            except Exception:
                log.exception("Check failed unexpectedly")
            await asyncio.sleep(self.cfg.check_interval_seconds)
