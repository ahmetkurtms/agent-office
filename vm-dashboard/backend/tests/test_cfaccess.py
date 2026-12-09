"""Signing in to Cloudflare Access (in front of Retina) with cloudflared, instead of pasting the CF_Authorization cookie."""

import base64
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.sync_tool as sync_tool
from app.cfaccess import CloudflareAccess, app_of
from app.config import Settings
from app.main import create_app


def jwt(minutes: float) -> str:
    exp = int((datetime.now(timezone.utc) + timedelta(minutes=minutes)).timestamp())
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{part({'alg': 'RS256'})}.{part({'exp': exp})}.sig"


class FakeCloudflared:
    """Answers `access token` with the current token (if signed in); `access login` signs in."""

    def __init__(self, minutes: float = 600):
        self.token = None
        self.minutes = minutes
        self.calls = []

    def run(self, args, timeout):
        self.calls.append(args[1:3])
        return (0, self.token + "\n") if self.token else (1, "Unable to find token for provided application.")

    def popen(self, args, **kw):
        self.calls.append(args[1:3])
        fake = self

        class Proc:
            stdout = iter(["A browser window should have opened at the following URL:\n",
                           "https://retina.roche.com/cdn-cgi/access/cli?redirect_url=x\n"])

            def wait(self):
                fake.token = jwt(fake.minutes)

            def kill(self):
                pass

        return Proc()


def test_app_of():
    assert app_of("https://retina.roche.com/cb/api/v3") == "https://retina.roche.com"
    assert app_of("") == ""


def test_token_is_cached_and_renewed_before_it_ends():
    fake = FakeCloudflared()
    cf = CloudflareAccess("cloudflared", fake.run, fake.popen)
    app = "https://retina.roche.com"
    assert cf.token(app) is None
    assert cf.token(app) is None and len(fake.calls) == 1  # not asked again right after it had none
    fake.token = jwt(60)
    assert cf.token(app, fresh=True) == fake.token
    assert cf.token(app) == fake.token and len(fake.calls) == 2  # kept in memory while good
    assert cf.expires_at(app).endswith("Z")
    cf._tokens[app] = (fake.token, datetime.now(timezone.utc) + timedelta(minutes=1))  # about to end: ask again
    fake.token = jwt(600)  # cloudflared has renewed it meanwhile
    assert cf.token(app) == fake.token and len(fake.calls) == 3
    fake.token = jwt(-5)  # ended: not used
    assert cf.token(app, fresh=True) is None


def test_not_installed(monkeypatch):
    monkeypatch.setattr("app.cfaccess.find_cloudflared", lambda: None)
    cf = CloudflareAccess()
    assert cf.exe is None and cf.token("https://retina.roche.com") is None
    with pytest.raises(RuntimeError, match="winget install --id Cloudflare.cloudflared"):
        cf.start_login("https://retina.roche.com", lambda: None)


@pytest.fixture
def fake_cf(monkeypatch):
    fake = FakeCloudflared()
    monkeypatch.setattr(sync_tool, "CloudflareAccess", lambda: CloudflareAccess("cloudflared", fake.run, fake.popen))
    return fake


@pytest.fixture
def api(tmp_path, fake_cf, monkeypatch):
    sync_tool._load(sync_tool.SYNC_DIR)  # puts test-case-sync on the import path, as the app does
    import retina_sync_dashboard.clients as c

    def retina_verify(self, timeout=120, attempts=4):  # Retina behind Cloudflare: refuses calls without a good token
        if self.headers.get("cf-access-token") != fake_cf.token or not fake_cf.token:
            raise c.ClientError("RETINA is behind Cloudflare Access: set the CF_Authorization token in Credentials (missing or expired).")
        return "ok"

    monkeypatch.setattr(c.RetinaClient, "verify", retina_verify)
    monkeypatch.setattr(c.AzureDevOpsClient, "verify", lambda self, timeout=120, attempts=4: "ok")
    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "data" / "t.db"), kubeconfig_dir=str(tmp_path / "ui"))
    with TestClient(create_app(settings, start_scheduler=False)) as client:
        yield client


def wait_login(api):
    for _ in range(100):
        status = api.get("/api/cloudflare/status").json()
        if status["login"]["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("the sign-in did not finish")


def test_sign_in_with_cloudflare_unlocks_retina(api, fake_cf):
    api.put("/api/credentials/azure_devops", json={"secret": "pat"})
    v = api.put("/api/credentials/retina", json={"user": "me", "secret": "pw"}).json()
    assert v["check"]["state"] == "rejected" and "Cloudflare" in v["check"]["message"]
    assert api.get("/api/tools").json()["sync"]["ready"] is False
    status = api.get("/api/cloudflare/status").json()
    assert status["available"] and status["app"] == "https://retina.roche.com" and not status["in_use"]

    started = api.post("/api/cloudflare/login", json={}).json()
    assert started["login"]["state"] in ("running", "done")
    status = wait_login(api)
    assert status["login"]["state"] == "done" and status["signed_in"] and status["in_use"] and status["expires_at"]
    assert status["login"]["url"].startswith("https://retina.roche.com/cdn-cgi/access/")
    assert api.get("/api/credentials").json()["retina"]["check"]["state"] == "ok"  # tried again once signed in
    assert api.get("/api/tools").json()["sync"]["ready"] is True
    assert api.app.state.sync_tool.service.settings.cf_access_token == fake_cf.token
    assert fake_cf.token not in api.get("/api/cloudflare/status").text  # the token never goes to the browser

    # the sign-in runs out: the tab locks and says why; a new sign-in fixes it
    fake_cf.token = None
    api.app.state.sync_tool.cloudflare._tokens.clear()
    needs = api.get("/api/tools").json()["sync"]["needs"]
    assert needs == [{"id": "retina", "name": "Retina", "why": "The Cloudflare sign-in has expired: sign in again"}]
    api.post("/api/cloudflare/login", json={})
    wait_login(api)
    assert api.get("/api/tools").json()["sync"]["ready"] is True


def test_renewed_token_reaches_the_tool(api, fake_cf):
    api.put("/api/credentials/retina", json={"user": "me", "secret": "pw"})
    api.post("/api/cloudflare/login", json={})
    wait_login(api)
    tool = api.app.state.sync_tool
    fake_cf.token = jwt(600)  # cloudflared has a newer one (e.g. signed in again in a terminal)
    tool.cloudflare._tokens.clear()
    api.get("/sync/api/config")  # any request to the tool picks it up
    assert tool.service.settings.cf_access_token == fake_cf.token


def test_pasted_cookie_wins(api, fake_cf):
    api.put("/api/credentials/retina", json={"user": "me", "secret": "pw"})
    api.post("/api/cloudflare/login", json={})
    wait_login(api)
    api.put("/api/credentials/retina", json={"cf_token": "pasted"})
    assert api.app.state.sync_tool.service.settings.cf_access_token == "pasted"
    assert api.get("/api/cloudflare/status").json()["in_use"] is False


def test_sign_in_needs_cloudflared(api, monkeypatch):
    monkeypatch.setattr(CloudflareAccess, "exe", property(lambda self: None))
    r = api.post("/api/cloudflare/login", json={})
    assert r.status_code == 409 and "winget install --id Cloudflare.cloudflared" in r.json()["detail"]
    assert api.get("/api/cloudflare/status").json()["available"] is False
