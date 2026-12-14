"""PersistentVolumes: what the VM page's Persistent Volumes tab lists (like OpenLens' Storage > Persistent Volumes),
and deleting the ones whose status is Released.

A PersistentVolume is cluster-wide. On a cluster of several VMs, a volume that lives on one node (local-path,
openebs-hostpath: they say so in their node affinity) is shown on that VM only; one that any node can use (NFS,
most CSI drivers) is shown on every VM of the cluster.

Released: the claim it was bound to was deleted, and its reclaim policy (Retain) kept the volume. No new claim can
bind to it, so it stays until someone deletes it. Deleting it removes the PersistentVolume object only: with Retain,
the data stays where it is (for local-path and openebs-hostpath: a directory on the VM's disk).

As with pods (podactions), each volume is read again just before, deleted only if it is still Released, and the
delete carries its uid, so a newer volume that got the same name is never hit. Needs `delete` on
`persistentvolumes`.
"""

from __future__ import annotations

import json
import logging
from typing import Callable, Iterable, Literal, Optional

from kubernetes import client
from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel

from .clusters import ClusterRef
from .config import Settings
from .health import parse_quantity
from .models import Status, VolumeInfo

log = logging.getLogger(__name__)

MAX_VOLUMES = 500  # per request
Outcome = Literal["deleted", "gone", "skipped", "forbidden", "failed"]  # as podactions'
DELETABLE_PHASE = "Released"
HOSTNAME_LABEL = "kubernetes.io/hostname"
PHASE_STATUS: dict[str, Status] = {"Bound": "healthy", "Available": "healthy", "Released": "warning",
                                   "Pending": "warning", "Failed": "unhealthy"}
# spec fields that say how the volume is used, not where its data is
NOT_SOURCE = {"capacity", "accessModes", "claimRef", "persistentVolumeReclaimPolicy", "storageClassName",
              "mountOptions", "volumeMode", "nodeAffinity", "volumeAttributesClassName"}


def _err(e: Exception) -> str:
    from .collector import _err as err  # here: the collector imports this module

    return err(e)


class VolumeDeleteResult(BaseModel):
    name: str
    outcome: Outcome  # gone: it was already deleted (counts as done)
    detail: Optional[str] = None


# (ref, settings, [name]) -> one result per volume; each is deleted only if it is still Released
DeleteVolumes = Callable[[ClusterRef, Settings, list[str]], list[VolumeDeleteResult]]


def _source(spec: dict) -> tuple[Optional[str], Optional[str]]:
    """(kind of storage, where its data is)."""
    for key, val in spec.items():
        if key in NOT_SOURCE or not isinstance(val, dict):
            continue
        if key == "csi":
            return f"csi:{val.get('driver') or '?'}", val.get("volumeHandle")
        if key == "nfs":
            return "nfs", f"{val.get('server', '')}:{val.get('path', '')}"
        return key, val.get("path")
    return None, None


def _affinity_node(spec: dict, node_by_hostname: dict[str, str]) -> Optional[str]:
    """The one node a local volume's node affinity allows (None: any node, or several)."""
    names: set[str] = set()
    terms = (((spec.get("nodeAffinity") or {}).get("required") or {}).get("nodeSelectorTerms")) or []
    for term in terms:
        for e in term.get("matchExpressions") or []:
            if e.get("key") == HOSTNAME_LABEL and e.get("operator") == "In":
                names.update(node_by_hostname.get(v, v) for v in e.get("values") or [])
        for f in term.get("matchFields") or []:
            if f.get("key") == "metadata.name" and f.get("operator") == "In":
                names.update(f.get("values") or [])
    return names.pop() if len(names) == 1 else None


def claim_users(pods: Iterable[dict]) -> dict[tuple[str, str], list[str]]:
    """(namespace, claim name) -> the pods (namespace/name) still running or starting that mount it."""
    out: dict[tuple[str, str], list[str]] = {}
    for pod in pods:
        meta, st = pod.get("metadata") or {}, pod.get("status") or {}
        if st.get("phase") in ("Succeeded", "Failed"):
            continue
        ns = meta.get("namespace", "")
        for v in (pod.get("spec") or {}).get("volumes") or []:
            claim = (v.get("persistentVolumeClaim") or {}).get("claimName")
            if claim:
                out.setdefault((ns, claim), []).append(f"{ns}/{meta.get('name', '')}")
    return out


def classify_volume(pv: dict, node_by_hostname: dict[str, str],
                    users: dict[tuple[str, str], list[str]]) -> VolumeInfo:
    meta, spec, st = pv.get("metadata") or {}, pv.get("spec") or {}, pv.get("status") or {}
    phase = st.get("phase") or "Unknown"
    claim = spec.get("claimRef") or {}
    capacity = (spec.get("capacity") or {}).get("storage")
    source, path = _source(spec)
    claim_ns, claim_name = claim.get("namespace"), claim.get("name")
    return VolumeInfo(
        name=meta.get("name", ""),
        uid=meta.get("uid"),
        phase=phase,
        status=PHASE_STATUS.get(phase, "warning"),
        storage_class=spec.get("storageClassName") or None,
        capacity=capacity,
        capacity_bytes=parse_quantity(capacity),
        access_modes=list(spec.get("accessModes") or []),
        reclaim_policy=spec.get("persistentVolumeReclaimPolicy"),
        volume_mode=spec.get("volumeMode"),
        claim_namespace=claim_ns,
        claim_name=claim_name,
        node=_affinity_node(spec, node_by_hostname),
        source=source,
        path=path,
        created_at=meta.get("creationTimestamp"),
        reason=st.get("reason"),
        message=st.get("message"),
        # a Released volume's claim is gone: a new claim with that name is bound elsewhere
        used_by=sorted(users.get((claim_ns, claim_name), [])) if phase == "Bound" and claim_name else [],
    )


def classify_volumes(pvs: list[dict], nodes: list[dict], pods: list[dict]) -> list[VolumeInfo]:
    node_by_hostname = {}
    for n in nodes:
        meta = n.get("metadata") or {}
        host = (meta.get("labels") or {}).get(HOSTNAME_LABEL)
        if host:
            node_by_hostname[host] = meta.get("name", "")
    users = claim_users(pods)
    return sorted((classify_volume(pv, node_by_hostname, users) for pv in pvs), key=lambda v: v.name)


def volumes_on(volumes: list[VolumeInfo], node: str, single: bool) -> list[VolumeInfo]:
    """The volumes a VM's page lists: all of a one-VM cluster's; else those on its node, and those any node can use."""
    return list(volumes) if single else [v for v in volumes if v.node in (None, node)]


def why_not(pv: Optional[dict]) -> Optional[tuple[Outcome, str]]:
    """Why this volume must not be deleted (None: delete it). `pv` None: it no longer exists."""
    if pv is None:
        return "gone", "already deleted"
    phase = (pv.get("status") or {}).get("phase") or "Unknown"
    if phase != DELETABLE_PHASE:
        return "skipped", f"it is {phase} now, no longer {DELETABLE_PHASE}"
    return None


def _api_error(e: ApiException, action: str) -> tuple[Outcome, str]:
    if e.status == 404:
        return "gone", "already deleted"
    if e.status == 403:
        return "forbidden", f"the kubeconfig's user may not {action} persistent volumes"
    if e.status == 409:  # the uid precondition failed: a new volume has this name now
        return "skipped", "a new volume with the same name replaced it"
    return "failed", _err(e)


def delete_volumes(ref: ClusterRef, settings: Settings, names: list[str]) -> list[VolumeDeleteResult]:
    """Deletes the given PersistentVolumes, each only if it is still Released. Raises when the cluster cannot be
    reached at all (bad kubeconfig, login plugin failed)."""
    timeout = settings.request_timeout_seconds
    out: list[VolumeDeleteResult] = []
    with ref.api_client() as api:
        core = client.CoreV1Api(api)
        for name in names:
            result = lambda outcome, detail=None: out.append(  # noqa: E731
                VolumeDeleteResult(name=name, outcome=outcome, detail=detail))
            try:
                pv = json.loads(core.read_persistent_volume(name, _preload_content=False, _request_timeout=timeout).data)
            except ApiException as e:
                result(*_api_error(e, "read"))
                continue
            except Exception as e:
                result("failed", _err(e))
                continue
            reason = why_not(pv)
            if reason:
                result(*reason)
                continue
            uid = (pv.get("metadata") or {}).get("uid")
            body = client.V1DeleteOptions(preconditions=client.V1Preconditions(uid=uid)) if uid else None
            try:
                core.delete_persistent_volume(name, body=body, _preload_content=False, _request_timeout=timeout)
            except ApiException as e:
                result(*_api_error(e, "delete"))
                continue
            except Exception as e:
                result("failed", _err(e))
                continue
            result("deleted")
    return out
