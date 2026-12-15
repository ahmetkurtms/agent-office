"""Runs the health check for all clusters on an interval, and on demand.

Each cluster has its own lock, held while it is checked: two checks of the same cluster never overlap (so its
snapshots are stored in order), but a check of one cluster never waits for another. So a VM that was just added, or
whose kubeconfig was just renewed, is checked right away, even while a full check is still waiting on slow or
unreachable VMs. Two full checks do not run at once: the second waits for the first.

progress() says how far a full check is (VMs done of all) and what each check running now is doing, for the
dashboard's progress bar; the checks report their steps through app.progress.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Optional

from apscheduler.schedulers.background import BackgroundScheduler

from .clusters import ClusterRef, discover_clusters
from .collector import collect_cluster
from .config import Settings
from .models import ClusterSnapshot
from .progress import reporting
from .store import Store

log = logging.getLogger(__name__)
JOB_ID = "health-check"


Discover = Callable[[Settings], list[ClusterRef]]
Collect = Callable[[ClusterRef, Settings, Optional[ClusterSnapshot]], ClusterSnapshot]
# Called after each cluster's check, outside its lock; must not block (e.g. starts a kubeconfig renewal in the background).
OnChecked = Callable[[ClusterRef, ClusterSnapshot], None]


class Monitor:
    def __init__(self, settings: Settings, store: Store, discover: Discover = discover_clusters,
                 collect: Collect = collect_cluster, on_checked: Optional[OnChecked] = None):
        self.settings = settings
        self.store = store
        self._discover, self._collect = discover, collect
        self.on_checked = on_checked
        self.clusters: list[ClusterRef] = discover(settings)
        self.last_run_at: Optional[str] = None
        self._all_lock = threading.Lock()  # one full check at a time
        self._guard = threading.Lock()  # guards _locks and _checking
        self._locks: dict[str, threading.Lock] = {}  # cluster id -> held while that cluster is checked
        self._checking: set[str] = set()  # clusters being checked now, by any kind of check
        self._full = False  # a check of every cluster is running
        # progress: what each check running now is doing (cluster id -> (step, since)), and how far the full check is
        self._steps: dict[str, tuple[str, float]] = {}
        self._full_step: Optional[str] = None  # what the full check does before its VMs are checked
        self._full_total = self._full_done = 0
        self._full_started: Optional[float] = None
        self._last_full: Optional[dict] = None  # the last full check that ended: how many VMs, how long
        self._scheduler: Optional[BackgroundScheduler] = None

    @property
    def running(self) -> bool:
        """A check of every cluster is running. Checks of single clusters (a VM just added, a kubeconfig just
        renewed, Check this VM) do not count: they hold up nothing else, so see `checking` for them."""
        return self._full

    @property
    def checking(self) -> list[str]:
        """The clusters being checked now (ids), whatever started the check."""
        with self._guard:
            return sorted(self._checking)

    def progress(self) -> dict:
        """How far the full check is, and what every check running now is doing (oldest first)."""
        now = time.time()
        with self._guard:
            steps = sorted(self._steps.items(), key=lambda kv: kv[1][1])
            names = {c.id: c.name for c in self.clusters}
            return {
                "running": self._full,
                "step": self._full_step,  # e.g. "Reading the kubeconfigs", before the VMs are checked
                "total": self._full_total,
                "done": self._full_done,
                "elapsed_seconds": round(now - self._full_started, 1) if self._full and self._full_started else None,
                "current": [{"id": cid, "name": names.get(cid, cid), "step": step, "seconds": round(now - since, 1)}
                            for cid, (step, since) in steps],
                "last": self._last_full,  # the last full check that ended: VMs checked, seconds, when
            }

    # ---- lifecycle

    def start(self) -> None:
        self._scheduler = BackgroundScheduler(timezone=timezone.utc)
        self._scheduler.add_job(
            self.run_all,
            "interval",
            minutes=self.settings.interval_minutes,
            id=JOB_ID,
            next_run_time=datetime.now(timezone.utc),  # first check right away
            max_instances=1,
            coalesce=True,
        )
        self._scheduler.start()

    def reschedule(self, minutes: float) -> None:
        """Applies a new check interval right away; the next check is `minutes` from now."""
        self.settings.interval_minutes = minutes
        if self._scheduler and self._scheduler.get_job(JOB_ID):
            self._scheduler.reschedule_job(JOB_ID, trigger="interval", minutes=minutes)

    def stop(self) -> None:
        if self._scheduler:
            self._scheduler.shutdown(wait=False)

    @property
    def next_run_at(self) -> Optional[str]:
        job = self._scheduler.get_job(JOB_ID) if self._scheduler else None
        return job.next_run_time.isoformat(timespec="seconds") if job and job.next_run_time else None

    # ---- checks

    def run_all(self) -> list[ClusterSnapshot]:
        with self._all_lock:
            with self._guard:
                self._full, self._full_started = True, time.time()
                self._full_total = self._full_done = 0
                self._full_step = "Reading the kubeconfigs"
            snaps: list[ClusterSnapshot] = []
            try:
                # Re-scan kubeconfigs each run so newly added kubeconfig files show up.
                self.clusters = self._discover(self.settings)
                if not self.clusters:
                    log.warning("no clusters found in %s", self.settings.kubeconfigs)
                with self._guard:
                    self._full_total, self._full_step = len(self.clusters), None
                snaps = self._run(self.clusters, full=True)
                return snaps
            finally:
                with self._guard:
                    self._last_full = {"checked": self._full_done, "seconds": round(time.time() - self._full_started, 1),
                                       "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                    self._full, self._full_step = False, None

    def run_one(self, cluster_id: str) -> Optional[ClusterSnapshot]:
        ref = self.get_ref(cluster_id)
        return self._run([ref])[0] if ref else None

    def run_refs(self, refs: list[ClusterRef]) -> list[ClusterSnapshot]:
        """Checks these clusters now. Waits only for checks of these same clusters, never for a full check."""
        return self._run(refs) if refs else []

    def _run(self, refs: list[ClusterRef], full: bool = False) -> list[ClusterSnapshot]:
        workers = max(1, min(self.settings.max_parallel_clusters, len(refs)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="collect") as pool:
            snaps = list(pool.map(lambda ref: self._check(ref, full), refs))
        self.store.purge(self.settings.history_days)
        self.last_run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return snaps

    def _lock_of(self, cluster_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(cluster_id, threading.Lock())

    def _step(self, cluster_id: str, step: str) -> None:
        with self._guard:
            self._steps[cluster_id] = (step, time.time())

    def _check(self, ref: ClusterRef, full: bool = False) -> ClusterSnapshot:
        lock = self._lock_of(ref.id)
        if lock.locked():
            self._step(ref.id, "Waiting for its other check to end")
        with lock:
            with self._guard:
                self._checking.add(ref.id)
            self._step(ref.id, "Starting")
            try:
                with reporting(lambda step: self._step(ref.id, step)):
                    snap = self._collect(ref, self.settings, self.store.latest(ref.id))
                self._step(ref.id, "Saving the results")
                changes = self.store.save(snap)
            finally:
                with self._guard:
                    self._checking.discard(ref.id)
                    self._steps.pop(ref.id, None)
                    if full:
                        self._full_done += 1
        log.info("%s: %s (%s) in %sms, %d change(s)", snap.id, snap.status, snap.reason, snap.duration_ms, len(changes))
        if self.on_checked:
            try:
                self.on_checked(ref, snap)
            except Exception:  # noqa: BLE001 - a hook must never fail the check
                log.exception("after checking %s", ref.id)
        return snap

    def rediscover(self) -> list[ClusterRef]:
        """Re-reads the kubeconfigs (e.g. after one was added) and returns the clusters that are new."""
        before = {c.id for c in self.clusters}
        self.clusters = self._discover(self.settings)
        return [c for c in self.clusters if c.id not in before]

    def get_ref(self, cluster_id: str) -> Optional[ClusterRef]:
        return next((c for c in self.clusters if c.id == cluster_id), None)
