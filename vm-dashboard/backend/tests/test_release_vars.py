"""Release variables: a variable group read from Azure DevOps' Library, shown under display names."""

import io
import json
import urllib.error

import pytest
from fastapi.testclient import TestClient

from app import release_vars
from app.config import Settings
from app.credentials import CredentialIn
from app.main import create_app
from app.release_vars import ReleaseVarsError, fetch_group, shape

from .test_podactions import _demo

WANTED = {"v1.1": {"ACU version": "r1_1_acuSoftwareVersion", "ACU date": "r1_1_date"},
          "v1.2": {"ACU version": "r1_2_acuSoftwareVersion", "Key": "r1_2_key"}}
GROUP = {"id": 7, "name": "nxa-vnv-release-variables", "modifiedBy": {"displayName": "Ann"}, "modifiedOn": "2026-12-01T10:00:00Z",
         "variables": {"R1_1_ACUSOFTWAREVERSION": {"value": "1.1.0"}, "r1_1_date": {"value": "2026-03-18"},
                       "r1_2_key": {"isSecret": True, "value": None}, "other": {"value": "x"}}}


def test_shape():
    out = shape(GROUP, WANTED, "nxa-vnv-release-variables", "https://dev.azure.com/org", "My Project")
    assert out.releases == ["v1.1", "v1.2"] and out.labels == ["ACU version", "ACU date", "Key"]
    got = {(v.release, v.label): (v.found, v.secret, v.value) for v in out.variables}
    assert got == {
        ("v1.1", "ACU version"): (True, False, "1.1.0"),  # names match without regard to case
        ("v1.1", "ACU date"): (True, False, "2026-03-18"),
        ("v1.2", "ACU version"): (False, False, None),  # not in the group
        ("v1.2", "Key"): (True, True, None),  # a secret's value is never shown
    }
    assert "other" not in {v.name for v in out.variables}
    assert out.modified_by == "Ann" and out.library_url.endswith("/My%20Project/_library?itemType=VariableGroups"
                                                                 "&view=VariableGroupView&variableGroupId=7")


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _answer(monkeypatch, body=None, status=None):
    seen = {}

    def urlopen(request, timeout, context):
        seen["url"], seen["auth"] = request.full_url, request.get_header("Authorization")
        if status:
            raise urllib.error.HTTPError(request.full_url, status, "x", {}, io.BytesIO(b""))
        return _Response(body if isinstance(body, bytes) else json.dumps(body).encode())

    monkeypatch.setattr(release_vars.urllib.request, "urlopen", urlopen)
    return seen


def test_fetch_group(monkeypatch):
    seen = _answer(monkeypatch, {"count": 2, "value": [{"name": "nxa-vnv-release-variables-old"}, GROUP]})
    assert fetch_group("https://dev.azure.com/org/", "My Project", "tok", "nxa-vnv-release-variables")["id"] == 7
    assert seen["url"].startswith("https://dev.azure.com/org/My%20Project/_apis/distributedtask/variablegroups?groupName=nxa-vnv")
    assert seen["auth"] == "Basic OnRvaw=="  # ":tok"


@pytest.mark.parametrize("answer, kind", [
    ({"status": 401}, "rejected"), ({"status": 403}, "forbidden"), ({"status": 404}, "not_found"),
    ({"status": 500}, "unreachable"), ({"body": b"<html>sign in</html>"}, "rejected"),
    ({"body": {"count": 0, "value": []}}, "not_found"),
])
def test_fetch_group_failures(monkeypatch, answer, kind):
    _answer(monkeypatch, **answer)
    with pytest.raises(ReleaseVarsError) as e:
        fetch_group("https://dev.azure.com/org", "p", "tok", "nxa-vnv-release-variables")
    assert e.value.kind == kind


def test_api_demo_reads_azure_devops(tmp_path, monkeypatch):
    """With --demo only the VMs are made up: the release variables come from Azure DevOps, with the saved connection."""
    api = _demo(tmp_path)
    assert api.get("/api/release-variables").json()["error_kind"] == "not_connected"  # nothing saved yet

    api.app.state.sync_tool.credentials.set("azure_devops", CredentialIn(secret="tok"))
    seen = _answer(monkeypatch, {"count": 1, "value": [GROUP]})
    out = api.get("/api/release-variables").json()
    assert seen["url"].startswith("https://dev.azure.com/diaitads/Nexus-Automation/_apis/distributedtask/variablegroups")
    assert out["error"] is None and out["releases"] == ["v1.1", "v1.2"]
    assert out["labels"] == ["ACU version", "ACU date", "LP version", "LP date"]
    assert len(out["variables"]) == 8 and out["library_url"].startswith("https://dev.azure.com/diaitads/")


def test_api_not_connected(tmp_path):
    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "t.db"), kubeconfig_dir=str(tmp_path / "kc"))
    with TestClient(create_app(settings, start_scheduler=False)) as api:
        out = api.get("/api/release-variables").json()
    assert out["error_kind"] == "not_connected" and len(out["variables"]) == 8 and not any(v["found"] for v in out["variables"])
