"""Test Case Sync at /sync/: it uses the Home page's connections, is locked until they work, and never asks for them."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


class Refused(Exception):
    pass


@pytest.fixture
def api(tmp_path, monkeypatch):
    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "data" / "t.db"), kubeconfig_dir=str(tmp_path / "ui"))
    app = create_app(settings, start_scheduler=False)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def clients(monkeypatch):
    """The sync package's clients, answering as the test says instead of calling Azure DevOps and Retina."""
    import retina_sync_dashboard.clients as c

    answers = {"azdo": None, "retina": None}  # None: accepted; else the ClientError to raise
    tried = []

    def verify(kind):
        def fake(self, timeout=120, attempts=4):
            tried.append((kind, self.headers.get("Authorization"), timeout, attempts))
            if answers[kind]:
                raise answers[kind]
            return "ok"
        return fake

    monkeypatch.setattr(c.AzureDevOpsClient, "verify", verify("azdo"))
    monkeypatch.setattr(c.RetinaClient, "verify", verify("retina"))
    return c, answers, tried


def connect(api):
    api.put("/api/credentials/azure_devops", json={"secret": "pat-1"})
    api.put("/api/credentials/retina", json={"user": "me", "secret": " pw "})


def service(api):
    return api.app.state.sync_tool.service


def test_locked_until_azure_devops_and_retina_work(api, clients):
    _, answers, tried = clients
    access = api.get("/api/tools").json()["sync"]
    assert access["ready"] is False and access["available"] is True
    assert [n["id"] for n in access["needs"]] == ["azure_devops", "retina"]
    page = api.get("/sync/")
    assert "needs its connections" in page.text and "Azure DevOps" in page.text and 'href="/#home"' in page.text
    assert 'location.replace("/#sync"' in page.text

    answers["retina"] = clients[0].ClientError("RETINA rejected the credentials (HTTP 401)", 401)
    v = api.put("/api/credentials/azure_devops", json={"secret": "pat-1"}).json()
    assert v["check"]["state"] == "ok" and v["ready"] is True
    v = api.put("/api/credentials/retina", json={"user": "me", "secret": "bad"}).json()
    assert v["check"]["state"] == "rejected" and "rejected" in v["check"]["message"] and v["ready"] is False
    needs = api.get("/api/tools").json()["sync"]["needs"]
    assert needs == [{"id": "retina", "name": "Retina", "why": "RETINA rejected the credentials (HTTP 401)"}]

    answers["retina"] = None
    v = api.put("/api/credentials/retina", json={"secret": "good"}).json()  # a change clears the old verdict and tries again
    assert v["check"]["state"] == "ok"
    assert api.get("/api/tools").json()["sync"] == {"ready": True, "needs": [], "available": True}
    assert "<title>Allure" in api.get("/sync/").text and 'location.replace("/#sync")' in api.get("/sync/").text
    assert api.get("/sync", follow_redirects=False).headers["location"] == "/sync/"
    assert all(t[2] == 20 and t[3] == 1 for t in tried)  # a quick single try, so Save answers fast


def test_unreachable_does_not_lock(api, clients):
    c, answers, _ = clients
    answers["azdo"] = c.ClientError("Connection failed for https://dev.azure.com: timed out")
    v = api.put("/api/credentials/azure_devops", json={"secret": "pat-1"}).json()
    assert v["check"]["state"] == "unreachable" and v["ready"] is True  # off the VPN now: the token may well be fine
    answers["azdo"] = None
    assert api.post("/api/credentials/azure_devops/check", json={}).json()["check"]["state"] == "ok"


def test_sync_tool_uses_saved_connections(api, clients):
    connect(api)
    s = service(api).settings
    assert s.azdo_pat == "pat-1" and s.azdo_org == "https://dev.azure.com/diaitads" and s.azdo_project == "Nexus-Automation"
    assert s.retina_auth == clients[0].RetinaClient.auth_from("me", " pw ", "")  # the password is kept as typed
    assert s.retina_web == "https://retina.roche.com/cb"
    assert (s.code_repo, s.code_branch, s.code_path) == ("nxa-test-automation", "main", "/test/E2E")

    api.put("/api/credentials/retina", json={"token": "Y2I6dG9r", "cf_token": "cf", "url": "https://r.example/cb/api/v3"})
    assert s.retina_auth == "Basic " + "bWU6IHB3IA=="  # user + password still win over the token when both are saved
    assert s.cf_access_token == "cf" and s.retina_web == "https://r.example/cb"
    assert (s.code_repo, s.code_branch, s.code_path) == ("nxa-test-automation", "main", "/test/E2E")  # its own, unchanged

    config = api.get("/sync/api/config").json()
    assert config["managed"] is True and config["azdoConfigured"] and config["retinaConfigured"]
    assert "pat-1" not in api.get("/sync/api/config").text

    api.delete("/api/credentials/azure_devops")  # forgotten on Home: the tool no longer has it either
    assert s.azdo_pat == "" and service(api).azdo is None


def test_sync_never_takes_credentials_itself(api, clients):
    connect(api)
    r = api.post("/sync/api/credentials", json={"azdoPat": "other"})
    assert r.status_code == 403 and "Home page" in r.json()["error"]
    assert api.post("/sync/api/credentials/clear", json={}).status_code == 403
    assert service(api).settings.azdo_pat == "pat-1"


def test_sync_api_errors_reach_the_page(api, clients):
    connect(api)

    def broken(self, name_filter=""):
        raise clients[0].ClientError("Azure DevOps rejected the PAT (401)", 401)

    import retina_sync_dashboard.clients as c
    c.AzureDevOpsClient.list_definitions, original = broken, c.AzureDevOpsClient.list_definitions
    try:
        r = api.get("/sync/api/pipelines?filter=e2e")
    finally:
        c.AzureDevOpsClient.list_definitions = original
    assert r.status_code == 502 and "rejected the PAT" in r.json()["error"]
    assert r.headers["cache-control"] == "no-store"


def test_demo_needs_no_navify_but_sync_still_needs_its_connections(tmp_path, clients):
    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "data" / "t.db"), kubeconfig_dir=str(tmp_path / "ui"))
    with TestClient(create_app(settings, start_scheduler=False, demo=True)) as client:
        tools = client.get("/api/tools").json()
        assert tools["vm"]["ready"] is True and tools["sync"]["ready"] is False
