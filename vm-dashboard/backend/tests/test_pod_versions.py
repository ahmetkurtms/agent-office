"""The pod versions view: every VM against every service of one namespace."""

from app.demo import NAMESPACE
from app.models import PodInfo, ServiceInfo
from app.vms import VMDetail, pod_version_matrix

from .test_podactions import _demo


def _svc(name, version, *pod_versions, ns="team-autocu", kind="Deployment", evicted=()):
    pods = [PodInfo(name=f"{name}-{i}", namespace=ns, status="healthy", version=v) for i, v in enumerate(pod_versions)]
    pods += [PodInfo(name=f"{name}-e{i}", namespace=ns, status="evicted", version=v) for i, v in enumerate(evicted)]
    return ServiceInfo(id=f"{ns}/{kind}/{name}", namespace=ns, kind=kind, name=name, status="healthy",
                       version=version, pods=pods)


def _vm(name, *services):
    return VMDetail(key=f"{name}/n", cluster_id=name, cluster_name=name, node="n", name=name, status="healthy",
                    reachable=True, services=list(services))


def test_matrix_rows_columns_and_differences():
    m = pod_version_matrix([
        _vm("vm-10", _svc("ui", "2", "2"), _svc("api", "1", "1", evicted=("0",))),
        _vm("vm-2", _svc("ui", "1", "1", "2"), _svc("api", "1", "1"), _svc("other", "9", "9", ns="kube-system")),
        _vm("vm-3", _svc("ui", "2", "2"), _svc("api", "1", "1", kind="StatefulSet")),
    ], "team-autocu")
    assert [r.name for r in m.rows] == ["vm-2", "vm-3", "vm-10"]  # natural order
    assert [c.name for c in m.columns] == ["api", "ui"]  # only the namespace asked for
    api, ui = m.columns
    assert (api.vms, api.usual, api.versions, api.differs, api.kinds) == (3, "1", ["1"], False, ["Deployment", "StatefulSet"])
    assert (ui.usual, ui.versions, ui.differs) == ("2", ["2", "1"], True)
    assert m.rows[0].cells["ui"].pod_versions == ["1", "2"]  # a rollout: both versions listed
    assert m.rows[2].cells["api"].pod_versions == ["1"]  # evicted pods do not count
    assert "other" not in m.rows[0].cells and m.namespaces == ["kube-system", "team-autocu"]


def test_api_on_demo_fleet(tmp_path):
    api = _demo(tmp_path)
    m = api.get("/api/pod-versions").json()
    assert m["namespace"] == NAMESPACE and NAMESPACE in m["namespaces"]
    assert len(m["rows"]) == len(api.get("/api/overview").json()["vms"])
    names = {c["name"] for c in m["columns"]}
    assert {"automation-system-management", "static-content-server", "management-ui"} <= names
    older = next(r for r in m["rows"] if r["name"] == "eu-vm-autocu-4107")
    assert older["cells"]["management-ui"]["pod_versions"] == ["1.1.0.3460085"]
    assert next(c for c in m["columns"] if c["name"] == "management-ui")["differs"]
    unreachable = next(r for r in m["rows"] if not r["reachable"])
    assert unreachable["cells"] == {}
    other = api.get("/api/pod-versions?namespace=flux-system").json()
    assert other["namespace"] == "flux-system" and any(c["name"] == "helm-controller" for c in other["columns"])
