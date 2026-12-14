"""PersistentVolumes: how they are read and shown per VM, and deleting Released ones (only if still Released, with
the uid as a precondition; fake in demo mode)."""

import json
from types import SimpleNamespace

import pytest
from kubernetes.client.exceptions import ApiException

from app import volumes
from app.config import Settings
from app.demo import FORBIDDEN, HEALTHY, PLATFORM_ONLY, REINSTALL, ROLLOUT, DemoFleet, demo_refs
from app.volumes import classify_volumes, volumes_on

from .test_podactions import FakeApi, _demo, _url


def _pv(name, phase="Bound", node=None, claim=("ns", "data-db-0"), **spec):
    pv = {"metadata": {"name": name, "uid": f"uid-{name}", "creationTimestamp": "2026-11-01T10:00:00Z"},
          "spec": {"capacity": {"storage": "8Gi"}, "accessModes": ["ReadWriteOnce"], "storageClassName": "local-path",
                   "persistentVolumeReclaimPolicy": "Retain", **spec},
          "status": {"phase": phase}}
    if claim:
        pv["spec"]["claimRef"] = {"namespace": claim[0], "name": claim[1]}
    if node:
        pv["spec"]["nodeAffinity"] = {"required": {"nodeSelectorTerms": [{"matchExpressions": [
            {"key": "kubernetes.io/hostname", "operator": "In", "values": [node]}]}]}}
    return pv


def _node(name, hostname):
    return {"metadata": {"name": name, "labels": {"kubernetes.io/hostname": hostname}}}


def _pod(ns, name, claim, phase="Running"):
    return {"metadata": {"namespace": ns, "name": name}, "status": {"phase": phase},
            "spec": {"volumes": [{"name": "data", "persistentVolumeClaim": {"claimName": claim}}, {"name": "tmp"}]}}


def test_classify_volumes():
    pvs = [
        _pv("pv-b", node="host-1", hostPath={"path": "/opt/local-path-provisioner/pv-b", "type": "DirectoryOrCreate"}),
        _pv("pv-a", "Released", node="vm-2", local={"path": "/var/openebs/local/pv-a"}),
        _pv("pv-c", "Failed", claim=None, csi={"driver": "nfs.csi.k8s.io", "volumeHandle": "srv#share"}),
        _pv("pv-d", "Pending", claim=("ns", "data-db-0")),
    ]
    pvs[2]["status"] |= {"reason": "VolumeFailedDelete", "message": "no deletable volume plugin matched"}
    pods = [_pod("ns", "db-0", "data-db-0"), _pod("ns", "old", "data-db-0", "Succeeded"), _pod("other", "x", "data-db-0")]
    out = {v.name: v for v in classify_volumes(pvs, [_node("vm-1", "host-1"), _node("vm-2", "vm-2")], pods)}
    assert list(out) == ["pv-a", "pv-b", "pv-c", "pv-d"]  # by name

    b = out["pv-b"]
    assert (b.phase, b.status, b.capacity, b.capacity_bytes, b.storage_class) == ("Bound", "healthy", "8Gi", 8 * 2**30, "local-path")
    assert (b.claim_namespace, b.claim_name, b.reclaim_policy, b.access_modes) == ("ns", "data-db-0", "Retain", ["ReadWriteOnce"])
    assert b.node == "vm-1"  # its affinity names the node's hostname label, not its name
    assert (b.source, b.path) == ("hostPath", "/opt/local-path-provisioner/pv-b")
    assert b.used_by == ["ns/db-0"]  # running pods of its claim's namespace only

    a = out["pv-a"]
    assert (a.status, a.node, a.source, a.used_by) == ("warning", "vm-2", "local", [])  # Released: its claim is gone
    c = out["pv-c"]
    assert (c.status, c.node, c.source, c.path, c.claim_name) == ("unhealthy", None, "csi:nfs.csi.k8s.io", "srv#share", None)
    assert (c.reason, c.message) == ("VolumeFailedDelete", "no deletable volume plugin matched")
    assert out["pv-d"].status == "warning" and out["pv-d"].used_by == []


def test_volumes_per_vm():
    vols = classify_volumes([_pv("on-1", node="vm-1"), _pv("on-2", node="vm-2"), _pv("anywhere")],
                            [_node("vm-1", "vm-1"), _node("vm-2", "vm-2")], [])
    assert [v.name for v in volumes_on(vols, "vm-1", single=False)] == ["anywhere", "on-1"]
    assert [v.name for v in volumes_on(vols, "vm-1", single=True)] == ["anywhere", "on-1", "on-2"]


class FakeCore:
    def __init__(self, pvs: dict, delete_errors: dict | None = None):
        self.pvs, self.delete_errors, self.deleted = pvs, delete_errors or {}, []

    def read_persistent_volume(self, name, **_):
        pv = self.pvs.get(name)
        if isinstance(pv, int):
            raise ApiException(status=pv)
        if pv is None:
            raise ApiException(status=404)
        return SimpleNamespace(data=json.dumps(pv).encode())

    def delete_persistent_volume(self, name, body=None, **_):
        if name in self.delete_errors:
            raise ApiException(status=self.delete_errors[name])
        self.deleted.append((name, body.preconditions.uid if body else None))


def test_only_still_released_volumes_are_deleted(monkeypatch):
    core = FakeCore({"released": _pv("released", "Released"), "bound-now": _pv("bound-now"), "no-read": 403,
                     "no-delete": _pv("no-delete", "Released"), "replaced": _pv("replaced", "Released"),
                     "broken": _pv("broken", "Released")},
                    delete_errors={"no-delete": 403, "replaced": 409, "broken": 500})
    monkeypatch.setattr(volumes.client, "CoreV1Api", lambda api: core)
    ref = SimpleNamespace(api_client=FakeApi)
    names = ["released", "bound-now", "gone", "no-read", "no-delete", "replaced", "broken"]
    results = volumes.delete_volumes(ref, Settings(), names)
    assert [(r.name, r.outcome) for r in results] == [
        ("released", "deleted"), ("bound-now", "skipped"), ("gone", "gone"), ("no-read", "forbidden"),
        ("no-delete", "forbidden"), ("replaced", "skipped"), ("broken", "failed"),
    ]
    assert results[1].detail == "it is Bound now, no longer Released"
    assert "may not delete persistent volumes" in results[4].detail
    assert core.deleted == [("released", "uid-released")]  # with the uid, so a newer volume of that name is safe


def _released(vm):
    return sorted(v["name"] for v in vm["volumes"] if v["phase"] == "Released")


def test_demo_lists_and_deletes_released_volumes(tmp_path):
    with _demo(tmp_path) as api:
        url = _url(REINSTALL)
        vm = api.get(url).json()
        assert vm["can_delete_volumes"] and len(_released(vm)) == 3
        bound = [v for v in vm["volumes"] if v["phase"] == "Bound"]
        assert bound and all(v["used_by"] for v in bound) and {v["storage_class"] for v in vm["volumes"]} >= {"local-path"}
        # not on the overview: it is only for the VM page
        assert "volumes" not in api.get("/api/overview").json()["vms"][0]

        gone, *kept = _released(vm)
        r = api.post(f"{url}/delete-volumes", json={"names": [gone, bound[0]["name"], "pvc-unknown"]}).json()
        assert r["demo"] and r["deleted"] == 1
        assert [(x["name"], x["outcome"]) for x in r["results"]] == [
            (gone, "deleted"), (bound[0]["name"], "skipped"), ("pvc-unknown", "skipped")]
        vm = api.get(url).json()
        assert _released(vm) == kept and any(v["name"] == bound[0]["name"] for v in vm["volumes"])
        # another VM's Released volume cannot be deleted from this VM's page
        other = _released(api.get(_url(PLATFORM_ONLY)).json())
        r = api.post(f"{url}/delete-volumes", json={"names": other[:1]}).json()
        assert r["deleted"] == 0 and r["results"][0]["detail"] == "it was not Released on this VM at the last check"
        assert api.post(f"{url}/delete-volumes", json={"names": []}).status_code == 422


def test_demo_failed_volume_is_shown_not_deletable(tmp_path):
    with _demo(tmp_path) as api:
        url = _url(ROLLOUT)
        [failed] = [v for v in api.get(url).json()["volumes"] if v["phase"] == "Failed"]
        assert failed["status"] == "unhealthy" and "no deletable volume plugin" in failed["message"]
        r = api.post(f"{url}/delete-volumes", json={"names": [failed["name"]]}).json()
        assert r["deleted"] == 0 and r["results"][0]["outcome"] == "skipped"


@pytest.mark.parametrize("setting", ["allow_deleting_released_volumes", "allow_deleting_evicted_pods"])
def test_demo_volume_deletion_needs_both_settings(tmp_path, setting):
    with _demo(tmp_path) as api:
        url = _url(REINSTALL)
        assert api.put("/api/settings", json={setting: False}).status_code == 200
        vm = api.get(url).json()
        assert vm["can_delete_volumes"] is False
        r = api.post(f"{url}/delete-volumes", json={"names": _released(vm)})
        assert r.status_code == 403
        assert len(_released(api.get(url).json())) == 3


def test_demo_volume_deletion_checks(tmp_path):
    with _demo(tmp_path) as api:
        assert api.get(f"/api/vms/{next(r.id for r in demo_refs() if r.name == FORBIDDEN)}/_").json()["can_delete_volumes"] is False
        url = _url(REINSTALL)
        assert api.post(f"{url}/delete-volumes", content="names=x",
                        headers={"content-type": "application/x-www-form-urlencoded"}).status_code in (415, 422)


def test_demo_fleet_skips_volumes_that_are_not_released():
    fleet = DemoFleet()
    ref = next(r for r in demo_refs() if r.name == HEALTHY)
    raw = fleet._raw(ref.id, fleet.t0)
    name = raw.volumes[0]["metadata"]["name"]
    [r] = fleet.delete_volumes(ref, Settings(), [name])
    assert (r.outcome, r.detail) == ("skipped", "it is Bound now, no longer Released")
    assert len(fleet._raw(ref.id, fleet.t0).volumes) == len(raw.volumes)
