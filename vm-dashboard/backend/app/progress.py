"""What a VM's check is doing right now ("Reading nodes and pods"...), for the progress bar of the dashboard.

A check runs in one thread from start to end (scheduler.Monitor._check), so the step is reported through that
thread: the Monitor sets a callback with `reporting()`, and the code doing the work calls `report()`. Outside a
check (no callback set) report() does nothing.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

_local = threading.local()


def report(step: str) -> None:
    """Says what the current check is doing now. A no-op outside a check."""
    cb: Optional[Callable[[str], None]] = getattr(_local, "cb", None)
    if cb:
        try:
            cb(step)
        except Exception:  # noqa: BLE001 - showing progress must never fail a check
            pass


@contextmanager
def reporting(cb: Callable[[str], None]) -> Iterator[None]:
    """report() calls made in this thread go to cb until the block ends."""
    prev = getattr(_local, "cb", None)
    _local.cb = cb
    try:
        yield
    finally:
        _local.cb = prev
