"""Renews Navify kubeconfigs before they stop working.

A kubeconfig built by Navify works for 16 hours, and says so in its last line:

    # Temporary access to cluster ch-vm-autocu-6932(f893a706-...). Will expire in 16.0 hours at 2026-12-02T23:26:57Z

It also names its edge (the VM's id in Navify): in that line, in its cluster name and in its server address. So for
every file in the app's kubeconfigs/ folder the app knows when it expires and where to get a new one. A file
without that line expires kubeconfig_lifetime_hours after it was fetched (pulled, uploaded or pasted, as
kubeconfigs.SOURCES_FILE records), or after it was last written when that is unknown.

At start-up, then every few minutes while the app runs, each file close to expiring is downloaded again from
Navify with its edge id. The new kubeconfig is compared with the current one: Navify may hand back the same one
while it is still valid, and that one would expire just the same. Only a different kubeconfig that lasts longer is
written over the old file (then its VMs are checked again); otherwise the app asks again a few minutes later.

A VM that cannot be reached also starts a renewal, whatever the expiry time says: an expired (or revoked) kubeconfig
is the usual cause, and the time in the file can be missing or wrong. This runs in the renewer's own threads, apart
from the checks, which never wait for it. If Navify hands back a different kubeconfig, it replaces the file and the
VM is checked again. If Navify hands back the very kubeconfig the file has, and it has not expired, the kubeconfig
is not the problem: the VM itself is unreachable. That is shown on the VM, and Navify is not asked again for that
kubeconfig for a while (UNREACHABLE_RECHECK_SECONDS), however often the VM is found unreachable.

A renewal can also be asked for by hand (the VM page's Renew kubeconfig): it starts at once, whatever the expiry
time, a pending retry or a recent confirmation say, and its outcome is shown on the VM.

A kubeconfig Navify has just built is not always accepted at once. So when its VMs cannot be reached right after it
was written, they are checked again a few times (RECHECK_AFTER_SECONDS), on timers that hold up no other renewal,
before the VM counts as unreachable with a kubeconfig that works. Until then the renewal is still under way (the VM
says so), and no other renewal of that file starts.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from pydantic import BaseModel

from .clusters import SKIP_SUFFIXES
from .config import Settings
from .kubeconfigs import MAX_BYTES, content_digest, load_sources, navify_facts, parse_time, same_content
from .navify import Navify, NavifyError

log = logging.getLogger(__name__)

CHECK_EVERY_SECONDS = 300  # how often expiry times are looked at while the app runs
SAME_RETRY_SECONDS = 300  # Navify gave back the current kubeconfig: ask again after this long
RETRY_AFTER_SECONDS = 15 * 60  # a failed renewal is tried again after this long
NO_EDGE_RETRY_SECONDS = 60 * 60  # ... or this long when the file names no Navify edge
# Navify confirmed the kubeconfig of a VM that is unreachable (or just gave it a new one): an unreachable VM does
# not make the app ask Navify again for this long. Renewing at the expiry time is not held back by it.
UNREACHABLE_RECHECK_SECONDS = 60 * 60
# A new kubeconfig whose VMs cannot be reached right away: wait this long before each further check of them.
RECHECK_AFTER_SECONDS = (15, 30, 60)

# (file, new kubeconfig, edge id): checks the new kubeconfig, writes it over the file and checks its VMs again;
# returns False when a VM of it could not be reached (None: not known).
Apply = Callable[[Path, str, str], Optional[bool]]
# (file): checks the VMs of this kubeconfig again; True when every one of them could be reached.
Recheck = Callable[[Path], bool]


class NoEdge(NavifyError):
    """The kubeconfig names no Navify edge, so it cannot be renewed."""


class SameKubeconfig(NavifyError):
    """Navify gave back the kubeconfig the file already has (or one that expires no later)."""


class RenewalState(BaseModel):
    expires_at: str  # when the kubeconfig stops working
    renew_at: str  # when the app renews it
    edge_id: Optional[str] = None
    renewing: bool = False
    rechecking: bool = False  # the new kubeconfig is written, its VMs could not be reached yet: checked again shortly
    error: Optional[str] = None  # why the last renewal did not work; it is tried again
    # when Navify last confirmed this very kubeconfig (handed back the same one, still valid, or a new one): if its VM
    # is unreachable anyway, the VM itself is the problem, not the kubeconfig
    confirmed_at: Optional[str] = None
    # the outcome of the last renewal asked for by hand, when it worked or there was nothing to renew (a failure is
    # `error`), and when it ended
    result: Optional[str] = None
    result_at: Optional[str] = None


@dataclass
class _Expiry:
    expires: datetime
    exact: bool  # Navify wrote the time in the kubeconfig (else it is estimated from the fetch time)
    edge_id: Optional[str]


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


class Renewer:
    def __init__(self, settings: Settings, navify: Navify, apply: Apply, parallel: int = 3,
                 recheck: Optional[Recheck] = None, recheck_after: tuple[float, ...] = RECHECK_AFTER_SECONDS):
        self.settings = settings
        self.navify = navify
        self._apply = apply
        self._recheck = recheck
        self._recheck_after = recheck_after
        self._lock = threading.Lock()
        self._busy: set[str] = set()  # file names being renewed (rechecks of a new kubeconfig included)
        self._rechecking: set[str] = set()  # file names whose new kubeconfig's VMs are checked again shortly
        self._later: dict[str, tuple[float, Optional[str]]] = {}  # file name -> (try again after, error or None)
        # file name -> (an unreachable VM asks Navify again after, digest of the kubeconfig Navify confirmed, when)
        self._confirmed: dict[str, tuple[float, str, str]] = {}
        self._results: dict[str, tuple[str, str]] = {}  # file name -> (when, outcome) of the last renewal asked by hand
        self._started = False
        self._pool = ThreadPoolExecutor(max_workers=parallel, thread_name_prefix="renew")
        self._stop = threading.Event()

    @property
    def kube_dir(self) -> Path:
        return Path(self.settings.kubeconfig_dir)

    # ---- lifecycle

    def start(self) -> None:
        """Checks the expiry times now (renewing what is due), then every few minutes. Until then, unreachable VMs
        start no renewal either."""
        self._started = True
        threading.Thread(target=self._loop, name="kubeconfig-renewal", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:  # noqa: BLE001 - the loop must keep going
                log.exception("checking kubeconfig expiry times failed")
            self._stop.wait(CHECK_EVERY_SECONDS)

    # ---- expiry times

    def _files(self) -> list[Path]:
        if not self.kube_dir.is_dir():
            return []
        return sorted(f for f in self.kube_dir.iterdir()
                      if f.is_file() and not f.name.startswith(".") and f.suffix.lower() not in SKIP_SUFFIXES)

    @staticmethod
    def _read(path: Path) -> str:
        return path.read_text(encoding="utf-8") if path.stat().st_size <= MAX_BYTES else ""

    def _expiry(self, path: Path, sources: dict[str, dict], content: Optional[str] = None) -> _Expiry:
        if content is None:
            content = self._read(path)
        facts = navify_facts(content)
        entry = sources.get(path.name) or {}
        edge_id = facts.edge_id or entry.get("edge_id")
        expires = parse_time(facts.expires_at) if facts.expires_at else None
        if expires:
            return _Expiry(expires, True, edge_id)
        fetched = parse_time(entry.get("fetched_at")) if entry.get("fetched_at") else None
        fetched = fetched or datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        return _Expiry(fetched + timedelta(hours=self.settings.kubeconfig_lifetime_hours), False, edge_id)

    def _renew_at(self, expires: datetime) -> datetime:
        lifetime = timedelta(hours=self.settings.kubeconfig_lifetime_hours)
        return expires - min(timedelta(minutes=self.settings.kubeconfig_renew_early_minutes), lifetime / 2)

    def states(self) -> dict[str, RenewalState]:
        """The renewal state of each kubeconfig in the app's folder, by file name."""
        sources = load_sources(self.kube_dir)
        with self._lock:
            busy, later, confirmed = set(self._busy), dict(self._later), dict(self._confirmed)
            results, rechecking = dict(self._results), set(self._rechecking)
        out: dict[str, RenewalState] = {}
        for f in self._files():
            try:
                content = self._read(f)
                exp = self._expiry(f, sources, content)
            except (OSError, UnicodeDecodeError):
                continue
            conf = confirmed.get(f.name)
            result_at, result = results.get(f.name, (None, None))
            out[f.name] = RenewalState(expires_at=_iso(exp.expires), renew_at=_iso(self._renew_at(exp.expires)),
                                       edge_id=exp.edge_id, renewing=f.name in busy, rechecking=f.name in rechecking,
                                       error=later.get(f.name, (0, None))[1],
                                       confirmed_at=conf[2] if conf and conf[1] == content_digest(content) else None,
                                       result=result, result_at=result_at)
        return out

    def check(self) -> list[str]:
        """Starts renewing (in the background) every kubeconfig that is due; returns their file names."""
        sources = load_sources(self.kube_dir)
        now = datetime.now(timezone.utc)
        started = []
        for f in self._files():
            try:
                exp = self._expiry(f, sources)
            except (OSError, UnicodeDecodeError):
                continue
            if now >= self._renew_at(exp.expires) and self._start(f):
                log.info("kubeconfig %s expire%s at %s: renewing it from Navify", f.name,
                         "d" if now >= exp.expires else "s", _iso(exp.expires))
                started.append(f.name)
        return started

    def unreachable(self, path: Path) -> bool:
        """A check could not reach a VM of this kubeconfig: asks Navify for a new one in the background (an expired
        kubeconfig is the usual cause) and returns at once, True when a renewal started. Not while one runs or waits to
        be retried, nor while Navify recently confirmed this very kubeconfig (then the VM itself is unreachable)."""
        if not self._started:
            return False
        try:
            digest = content_digest(self._read(path))
        except (OSError, UnicodeDecodeError):
            return False
        with self._lock:
            conf = self._confirmed.get(path.name)
        if conf and conf[0] > time.time() and conf[1] == digest:
            return False
        started = self._start(path, forced=True)
        if started:
            log.info("a VM of kubeconfig %s is unreachable: asking Navify for a new kubeconfig, in case it expired",
                     path.name)
        return started

    def renew_now(self, path: Path) -> bool:
        """Renews this kubeconfig now, as asked by hand, in the background; False when it is being renewed already.
        Not held back by a pending retry or a recent confirmation; any kubeconfig Navify hands back that differs from
        the current one replaces it."""
        started = self._start(path, forced=True, manual=True)
        if started:
            log.info("renewing kubeconfig %s from Navify, as asked", path.name)
        return started

    # ---- renewing

    def _start(self, path: Path, forced: bool = False, manual: bool = False) -> bool:
        """forced: renew even when Navify's kubeconfig expires no later than the current one (the VM is unreachable,
        or the renewal was asked for by hand). manual: asked for by hand, so a pending retry does not hold it back."""
        with self._lock:
            if self._stop.is_set() or path.name in self._busy:
                return False
            later = self._later.get(path.name)
            if later and later[0] > time.time() and not manual:
                return False
            self._busy.add(path.name)
            if manual:
                self._results.pop(path.name, None)
        try:
            self._pool.submit(self._renew, path, forced, manual)
        except RuntimeError:  # the app is shutting down
            with self._lock:
                self._busy.discard(path.name)
            return False
        return True

    def _renew(self, path: Path, forced: bool = False, manual: bool = False) -> None:
        """forced: a VM of this kubeconfig is unreachable, or the renewal was asked for by hand. Then any kubeconfig
        Navify hands back that differs from the current one replaces it, even one that expires no later.
        manual: asked for by hand, so its outcome is kept for the VM page."""
        retry, error = 0.0, None
        result: Optional[str] = None  # the outcome, for a renewal asked for by hand
        confirmed: Optional[str] = None  # digest of the kubeconfig Navify confirmed, if it did
        handed_over = False  # the new kubeconfig's VMs are checked again shortly: _recheck_step finishes the renewal
        try:
            current = path.read_text(encoding="utf-8")
            exp = self._expiry(path, load_sources(self.kube_dir), current)
            if not exp.edge_id:
                raise NoEdge(f"kubeconfigs/{path.name} does not name a Navify edge (no id in its cluster name, server "
                             "address or Navify's note), so it cannot be renewed. Add the VM again from Navify.", 404)
            content = self.navify.kubeconfig(exp.edge_id)
            new_expires = navify_facts(content).expires_at
            if same_content(content, current) or (
                    not forced and exp.exact and new_expires
                    and parse_time(new_expires) <= exp.expires):  # type: ignore[operator]
                raise SameKubeconfig(f"Navify gave back the kubeconfig that expires at {_iso(exp.expires)}.")
            reachable = self._apply(path, content, exp.edge_id)
            result = f"Got a new kubeconfig from Navify{f' (expires at {new_expires})' if new_expires else ''}."
            confirmed = content_digest(content)  # brand new: if its VM is still unreachable, the VM is the problem
            if reachable is False and self._recheck and self._recheck_after:
                # Navify has just built it: it may not be accepted yet. Check its VMs again before deciding.
                handed_over = self._schedule_recheck(path, 0, (manual, result, confirmed))
        except SameKubeconfig as e:
            expired = datetime.now(timezone.utc) >= exp.expires
            if forced and not expired:
                # Navify hands back the kubeconfig the file has, and it still works: if its VM is unreachable, the
                # kubeconfig is not the problem, the VM itself is unreachable.
                confirmed = content_digest(current)
                result = (f"Navify gave back the kubeconfig this VM already has. It still works (until "
                          f"{_iso(exp.expires)}), so there was nothing to renew.")
                log.info("kubeconfig %s is the one Navify gives out and has not expired%s", path.name,
                         "" if manual else ": its VM itself is unreachable")
            else:
                # Navify keeps a kubeconfig until it expires: ask again soon. Only a problem once it has expired.
                retry = SAME_RETRY_SECONDS
                error = f"{e} It has expired; asking Navify again every few minutes." if expired else None
                log.info("kubeconfig %s not renewed yet: %s", path.name, e)
        except Exception as e:  # noqa: BLE001 - a worker must survive anything one renewal does
            error = str(getattr(e, "detail", None) or e) or type(e).__name__
            if isinstance(e, NavifyError):
                log.warning("could not renew kubeconfig %s: %s", path.name, error)
            else:
                log.exception("renewing kubeconfig %s failed", path.name)
            retry = NO_EDGE_RETRY_SECONDS if isinstance(e, NoEdge) else RETRY_AFTER_SECONDS
        else:
            log.info("renewed kubeconfig %s from Navify edge %s (now expires at %s)", path.name, exp.edge_id,
                     new_expires or "unknown")
        finally:
            if not handed_over:
                self._finish(path.name, retry, error, manual, result, confirmed)

    def _finish(self, name: str, retry: float, error: Optional[str], manual: bool, result: Optional[str],
                confirmed: Optional[str]) -> None:
        """The renewal of this file is over: what to do next time, and its outcome."""
        with self._lock:
            self._busy.discard(name)
            self._rechecking.discard(name)
            if retry:
                self._later[name] = (time.time() + retry, error)
            else:
                self._later.pop(name, None)
            if manual and result:
                self._results[name] = (_iso(datetime.now(timezone.utc)), result)
            if confirmed:
                self._confirmed[name] = (time.time() + UNREACHABLE_RECHECK_SECONDS, confirmed,
                                         _iso(datetime.now(timezone.utc)))

    # ---- a new kubeconfig whose VMs could not be reached at once

    def _schedule_recheck(self, path: Path, attempt: int, outcome: tuple[bool, Optional[str], Optional[str]]) -> bool:
        """Checks the VMs of this file again after RECHECK_AFTER_SECONDS[attempt], on a timer (no renewal waits for it).
        outcome: (manual, result, confirmed) of the renewal, kept for when the rechecks end. False: not scheduled."""
        if self._stop.is_set() or attempt >= len(self._recheck_after):
            return False
        with self._lock:
            self._rechecking.add(path.name)
        timer = threading.Timer(self._recheck_after[attempt], self._recheck_step, args=(path, attempt, outcome))
        timer.daemon = True
        timer.start()
        return True

    def _recheck_step(self, path: Path, attempt: int, outcome: tuple[bool, Optional[str], Optional[str]]) -> None:
        manual, result, confirmed = outcome
        reachable = False
        if not self._stop.is_set():
            try:
                reachable = bool(self._recheck(path)) if self._recheck else False
            except Exception:  # noqa: BLE001 - the renewal must end whatever a check does
                log.exception("checking the VMs of kubeconfig %s again failed", path.name)
        if reachable:
            log.info("the VMs of kubeconfig %s can be reached with the new kubeconfig (check %d after it was written)",
                     path.name, attempt + 2)
        elif self._schedule_recheck(path, attempt + 1, outcome):
            return
        else:
            log.info("the VMs of kubeconfig %s still cannot be reached with the new kubeconfig", path.name)
            if result:
                result += " The VM still cannot be reached with it."
        self._finish(path.name, 0.0, None, manual, result, confirmed)
