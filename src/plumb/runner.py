"""Ties the modules together: scheduled Checks, Apply and Undo under one lock, gravity."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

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
from .diff import CheckResult, Drift, Status, compare, fingerprint, mark_conflicts
from .history import HistoryStore, InstanceState
from .items import Item, Key, Setting, identity
from .notify import Event, Notifier, drift_summary, transitions
from .pihole import ClientFactory, InstanceUnreachable, PiholeClient, PiholeError

log = logging.getLogger(__name__)

AUTO_TRIES = 2  # an Auto-revert and one retry; Drift that comes back again waits for a person
LOOP_NOTE = (
    "keeps coming back after Auto-revert, so it's left as Drift. See Troubleshooting: "
    "“A Drift keeps coming back after a Revert”."
)
# (Primary's state, Replica's state, Auto-reverts so far) for one Item's Drift
Tries = dict[tuple[Setting, Key], tuple[Item | None, Item | None, int]]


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
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        # shortcut: in memory, so a restart forgets loops and held Undos; persist if that bites
        self._auto_tries: dict[str, Tries] = {}  # Replica -> its Auto-reverted Drift
        self._auto_guarded: set[tuple[str, Setting]] = set()  # mass-deletes already notified

    async def replace_instances(self, instances: list[InstanceConfig], save) -> CheckResult:
        """Managing Instances: save the new Primary (first) and Replicas, then Check them."""
        async with self._lock:  # never mid-Check, mid-Revert or mid-Undo
            save(instances)
            self.cfg.primary, self.cfg.replicas = instances[0], instances[1:]
        return await self.check()

    # -- Check -------------------------------------------------------------------

    async def check(self) -> CheckResult:
        async with self._lock:
            return await self._check()

    async def _snapshot(self, name: str):
        async with self.client_factory(self.cfg.instance(name)) as client:
            return await client.snapshot()

    async def _check(self, auto: bool = True) -> CheckResult:
        now = datetime.now(UTC)
        primary = self.cfg.primary.name
        try:
            p_snap = await self._snapshot(primary)
        except (InstanceUnreachable, PiholeError) as err:
            log.warning("Check skipped: Primary %s", err)
            prev_drift = self.latest.drift if self.latest else {}
            result = CheckResult(
                at=now,
                primary_reachable=False,
                statuses={primary: "unreachable", **{r.name: "stale" for r in self.cfg.replicas}},
                drift={r.name: prev_drift.get(r.name, []) for r in self.cfg.replicas},
            )
            self._record_state(primary, "unreachable", None, now, {})
            self.latest = result
            return result

        drift: dict[str, list[Drift]] = {}
        unreachable: set[str] = set()
        for rep in self.cfg.replicas:
            try:
                r_snap = await self._snapshot(rep.name)
                drift[rep.name] = compare(p_snap, rep.name, r_snap)
                self.item_counts[rep.name] = item_counts(r_snap)
            except (InstanceUnreachable, PiholeError) as err:
                log.warning("Replica unreachable: %s", err)
                drift[rep.name] = []
                unreachable.add(rep.name)
        drift = mark_conflicts(drift)
        if auto and await self._auto_revert(drift, unreachable):
            return await self._check(auto=False)  # what's left after Auto-revert is the result

        statuses: dict[str, Status] = {primary: "ok"}
        for rep in self.cfg.replicas:
            if rep.name in unreachable:
                statuses[rep.name] = "unreachable"
            else:
                statuses[rep.name] = "drift" if drift[rep.name] else "ok"

        grouped: dict[Event, list[tuple[str, str]]] = {}
        self._record_state(primary, "ok", "", now, grouped)
        for rep in self.cfg.replicas:
            status = statuses[rep.name]
            fp = None if status == "unreachable" else fingerprint(drift[rep.name])
            self._record_state(rep.name, status, fp, now, grouped, drift[rep.name])
        for event, items in grouped.items():  # one notification per event type, not per Replica
            self.notifier.emit_grouped(event, items)

        for name in self.rebuilding:
            if statuses.get(name) in ("ok", "drift"):
                statuses[name] = "rebuilding"
        self.latest = CheckResult(now, True, statuses, drift)
        return self.latest

    async def _auto_revert(self, drift: dict[str, list[Drift]], unreachable: set[str]) -> bool:
        """Revert plain Drift on opted-in Replicas, under the lock. Returns whether it wrote."""
        notes: list[tuple[str, str]] = []
        gravity: set[str] = set()
        wrote = False
        for rep in self.cfg.replicas:
            if not rep.auto_revert or rep.name in unreachable:
                continue
            old, tries = self._auto_tries.get(rep.name, {}), {}
            lines: list[str] = []
            todo: list[tuple[Drift, int]] = []
            for d in drift[rep.name]:
                if d.conflict:  # a person decides which Replica is right
                    continue
                k = (d.setting, d.key)
                prev = old.get(k)
                n = prev[2] if prev and prev[:2] == (d.primary_state, d.replica_state) else 0
                tries[k] = (d.primary_state, d.replica_state, n)
                if n < AUTO_TRIES:
                    todo.append((d, n))
                elif n == AUTO_TRIES:  # tell once, then stay quiet until it changes
                    lines.append(f"{identity(d.setting, d.key)} {LOOP_NOTE}")
                    tries[k] = (d.primary_state, d.replica_state, n + 1)
            self._auto_tries[rep.name] = tries  # Drift that cleared or changed starts again

            hit = mass_delete(self.item_counts.get(rep.name, {}), [d for d, _ in todo])
            for setting in hit:
                if (rep.name, setting) not in self._auto_guarded:
                    lines.append(
                        "Auto-revert skipped. "
                        + mass_delete_message(rep.name, {setting: hit[setting]})
                    )
            self._auto_guarded = {g for g in self._auto_guarded if g[0] != rep.name}
            self._auto_guarded |= {(rep.name, s) for s in hit}
            todo = [(d, n) for d, n in todo if d.setting not in hit]

            if todo:
                await self.wait_for_gravity()  # gravity drops writes made while it runs
                seen = {(d.setting, d.key): d for d, _ in todo}
                try:
                    results, names = await apply_action(
                        "revert",
                        rep.name,
                        list(seen),
                        seen,
                        self.cfg,
                        self.history,
                        self.client_factory,
                        "auto",
                    )
                except MassDelete as err:  # the Replica changed since its snapshot
                    results, names = [], set()
                    lines.append(f"Auto-revert skipped. {err}")
                wrote = True
                gravity |= names
                for d, n in todo:
                    tries[d.setting, d.key] = (d.primary_state, d.replica_state, n + 1)
                done = [identity(r.setting, r.key) for r in results if r.ok]
                if done:
                    lines.insert(0, f"Reverted {len(done)}: {', '.join(done)}")
                lines += [
                    f"Couldn't revert {identity(r.setting, r.key)}: {r.message}"
                    for r in results
                    if not r.ok
                ]
            if lines:
                notes.append((rep.name, "\n".join(lines)))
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
                except MassDelete as err:
                    out[rep.name] = [ItemResult(s, k, False, str(err)) for s, k in mine]
        self._start_gravity(gravity)
        await self.check()
        return out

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
                tries[entry.setting, entry.item_key] = (entry.after, entry.before, AUTO_TRIES + 1)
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
                await client.run_gravity()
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

    async def run_forever(self) -> None:
        while True:
            try:
                if self.cfg.primary is not None:  # nothing to Check until Setup is finished
                    await self.check()
            except Exception:
                log.exception("Check failed unexpectedly")
            await asyncio.sleep(self.cfg.check_interval_seconds)
