"""Renewing a kubeconfig from Navify, and checking its VMs again when the new one is not accepted at once."""

import time
from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.renewal import Renewer

EDGE = "f893a706-1182-4854-97b0-78f2043052c5"


def kubeconfig(token: str, hours: float) -> str:
    at = (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (f"apiVersion: v1\nkind: Config\nusers:\n- name: u\n  user: {{token: {token}}}\n"
            f"# Temporary access to cluster ch-vm-test({EDGE}). Will expire in 16.0 hours at {at}\n")


class FakeNavify:
    def __init__(self, content: str):
        self.content = content

    def kubeconfig(self, edge_id: str) -> str:
        assert edge_id == EDGE
        return self.content


def setup(tmp_path, reachable_after: int, apply_reachable: bool = False):
    """A kubeconfig file that expired; Navify hands out a new one. Its VMs can be reached from the
    `reachable_after`-th recheck on (0: never)."""
    kube_dir = tmp_path / "kubeconfigs"
    kube_dir.mkdir()
    path = kube_dir / "vm.yaml"
    path.write_text(kubeconfig("old", -1), encoding="utf-8")
    calls = {"apply": 0, "recheck": 0}

    def apply(p, content, edge_id):
        calls["apply"] += 1
        p.write_text(content, encoding="utf-8")
        return apply_reachable

    def recheck(p):
        calls["recheck"] += 1
        return bool(reachable_after) and calls["recheck"] >= reachable_after

    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "t.db"), kubeconfig_dir=str(kube_dir))
    renewer = Renewer(settings, FakeNavify(kubeconfig("new", 16)), apply, recheck=recheck, recheck_after=(.05, .05, .05))
    return renewer, path, calls


def wait_until(condition, timeout=5.0):
    end = time.time() + timeout
    while not condition() and time.time() < end:
        time.sleep(.01)
    return condition()


def test_rechecked_until_reachable(tmp_path):
    renewer, path, calls = setup(tmp_path, reachable_after=2)
    assert renewer.renew_now(path)
    assert wait_until(lambda: renewer.states()["vm.yaml"].rechecking)
    state = renewer.states()["vm.yaml"]
    assert state.renewing  # still under way while its VMs are checked again: no other renewal starts meanwhile
    assert not renewer.renew_now(path)
    assert wait_until(lambda: not renewer.states()["vm.yaml"].renewing)
    state = renewer.states()["vm.yaml"]
    assert (calls["apply"], calls["recheck"]) == (1, 2)
    assert not state.rechecking
    assert state.result and "still cannot" not in state.result
    renewer.stop()


def test_given_up_after_the_last_recheck(tmp_path):
    renewer, path, calls = setup(tmp_path, reachable_after=0)
    assert renewer.renew_now(path)
    assert wait_until(lambda: calls["recheck"] == 3 and not renewer.states()["vm.yaml"].renewing)
    state = renewer.states()["vm.yaml"]
    assert "still cannot be reached" in state.result
    assert state.confirmed_at  # the kubeconfig is new and works: the VM itself is the problem
    renewer.stop()


def test_no_recheck_when_reachable_at_once(tmp_path):
    renewer, path, calls = setup(tmp_path, reachable_after=0, apply_reachable=True)
    assert renewer.renew_now(path)
    assert wait_until(lambda: not renewer.states()["vm.yaml"].renewing)
    time.sleep(.2)
    assert (calls["apply"], calls["recheck"]) == (1, 0)
    renewer.stop()


def test_stop_ends_the_rechecks(tmp_path):
    renewer, path, calls = setup(tmp_path, reachable_after=0)
    renewer._recheck_after = (.3, .3, .3)
    assert renewer.renew_now(path)
    assert wait_until(lambda: renewer.states()["vm.yaml"].rechecking)
    renewer.stop()
    assert wait_until(lambda: not renewer.states()["vm.yaml"].renewing, timeout=3)
    assert calls["recheck"] == 0  # stopped: the timer ends the renewal without checking again
