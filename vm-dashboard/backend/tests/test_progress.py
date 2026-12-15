"""The progress of Check all VMs: how many VMs are done, and what each check running now is doing."""

import threading
import time

from app.clusters import ClusterRef
from app.collector import new_snapshot
from app.config import Settings
from app.health import utcnow
from app.progress import report
from app.scheduler import Monitor
from app.store import Store

from .fleet import fleet_app


def _wait(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_progress_of_a_full_check(tmp_path):
    refs = [ClusterRef(id=f"c{i}", name=f"vm-{i}", kubeconfig="(test)", context=f"c{i}") for i in range(3)]
    release = {r.id: threading.Event() for r in refs}

    def collect(ref, settings, prev=None):
        report("Reading nodes and pods")
        release[ref.id].wait(10)
        return new_snapshot(ref, utcnow())

    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "p.db"), max_parallel_clusters=2)
    monitor = Monitor(settings, Store(settings.db_path), discover=lambda s: refs, collect=collect)
    idle = monitor.progress()
    assert (idle["running"], idle["total"], idle["current"], idle["last"]) == (False, 0, [], None)

    run = threading.Thread(target=monitor.run_all)
    run.start()
    # two at a time: the first two VMs are being read, the third waits for a free slot
    assert _wait(lambda: len(monitor.progress()["current"]) == 2)
    p = monitor.progress()
    assert (p["running"], p["total"], p["done"]) == (True, 3, 0) and p["elapsed_seconds"] is not None
    assert [(c["name"], c["step"]) for c in p["current"]] == [("vm-0", "Reading nodes and pods"), ("vm-1", "Reading nodes and pods")]

    release["c0"].set()
    assert _wait(lambda: monitor.progress()["done"] == 1 and "vm-2" in [c["name"] for c in monitor.progress()["current"]])
    assert "vm-0" not in [c["name"] for c in monitor.progress()["current"]]
    release["c1"].set()
    release["c2"].set()
    run.join(10)

    done = monitor.progress()
    assert (done["running"], done["current"], done["last"]["checked"]) == (False, [], 3)
    assert done["last"]["seconds"] >= 0 and done["last"]["at"]
    # a check of one VM shows its step, but is not part of the count
    release["c0"].clear()
    one = threading.Thread(target=monitor.run_one, args=("c0",))
    one.start()
    assert _wait(lambda: [c["name"] for c in monitor.progress()["current"]] == ["vm-0"])
    assert monitor.progress()["running"] is False and monitor.progress()["done"] == 3
    release["c0"].set()
    one.join(10)


def test_check_progress_endpoint(tmp_path):
    with fleet_app(tmp_path) as api:
        p = api.get("/api/check-progress").json()
        assert p["running"] is False and p["current"] == [] and p["last"]["checked"] == 12
