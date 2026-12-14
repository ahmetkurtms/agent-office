"""The hardware view: every VM's machine, as its node reports it."""

from app.health import classify_node

from .test_podactions import _demo

NODE = {
    "metadata": {"name": "n1", "labels": {"kubernetes.io/hostname": "host-1", "kubernetes.io/arch": "arm64",
                                          "node.kubernetes.io/instance-type": "m6g.xlarge",
                                          "topology.kubernetes.io/zone": "eu-1a", "topology.kubernetes.io/region": "eu-1"}},
    "spec": {},
    "status": {
        "conditions": [{"type": "Ready", "status": "True"}],
        "capacity": {"cpu": "4", "memory": "16Gi", "ephemeral-storage": "100Gi", "pods": "110", "hugepages-2Mi": "0",
                     "nvidia.com/gpu": "1"},
        "allocatable": {"cpu": "3900m", "memory": "15Gi", "ephemeral-storage": "90Gi", "pods": "100"},
        "addresses": [{"type": "InternalIP", "address": "10.0.0.1"}, {"type": "ExternalIP", "address": "1.2.3.4"}],
        "nodeInfo": {"kernelVersion": "6.1", "containerRuntimeVersion": "containerd://2.0", "operatingSystem": "linux",
                     "machineID": "abc", "systemUUID": "UUID-1", "bootID": "boot-1"},
    },
}


def test_node_hardware_details():
    n = classify_node(NODE)
    assert (n.hostname, n.internal_ip, n.external_ip) == ("host-1", "10.0.0.1", "1.2.3.4")
    assert (n.architecture, n.operating_system, n.kernel_version, n.container_runtime) == ("arm64", "linux", "6.1", "containerd://2.0")
    assert (n.machine_id, n.system_uuid, n.boot_id) == ("abc", "UUID-1", "boot-1")
    assert (n.instance_type, n.zone, n.region) == ("m6g.xlarge", "eu-1a", "eu-1")
    assert (n.cpu_total_millicores, n.cpu_capacity_millicores) == (4000, 3900)
    assert (n.memory_total_bytes, n.memory_capacity_bytes) == (16 * 2**30, 15 * 2**30)
    assert (n.disk_capacity_bytes, n.disk_allocatable_bytes, n.pods_capacity) == (100 * 2**30, 90 * 2**30, 100)
    assert n.hugepages == {"hugepages-2Mi": "0"} and n.gpus == {"nvidia.com/gpu": "1"}


def test_api_on_demo_fleet(tmp_path):
    api = _demo(tmp_path)
    rows = api.get("/api/hardware").json()
    assert len(rows) == len(api.get("/api/overview").json()["vms"])
    lab = next(r for r in rows if r["name"] == "lab-autocu01")
    hw = lab["node_info"]
    assert hw["cpu_total_millicores"] == 16000 and hw["instance_type"] == "bare-metal-16c-48g"
    assert hw["kernel_version"] and hw["container_runtime"] and hw["system_uuid"] and hw["pods_capacity"] == 110
    assert lab["pods"] > 0 and lab["server_version"]
    # finished pods (Completed jobs, evicted) do not take a place on the node: 4109 keeps 208 old ones
    busy = next(r for r in rows if r["name"] == "eu-vm-autocu-4109")
    assert busy["pods_active"] + busy["pods_finished"] == busy["pods"] and busy["pods_finished"] > 100
    assert busy["pods_active"] <= busy["node_info"]["pods_capacity"]
    assert next(r for r in rows if not r["reachable"])["node_info"] is None
