"""The pages around the dashboard (Home at /, Agent Office at /office/) and the tools' credentials."""

import json

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings
from app.main import create_app


@pytest.fixture
def api(tmp_path, monkeypatch):
    home, office, dist = tmp_path / "home", tmp_path / "office", tmp_path / "dist"
    home.mkdir()
    office.mkdir()
    (dist / "assets").mkdir(parents=True)
    (home / "index.html").write_text("<p>home</p>")
    (home / "home.js").write_text("// js")
    (office / "index.html").write_text("<p>office</p>")
    (dist / "index.html").write_text("<p>dashboard</p>")
    (dist / "assets" / "index-abc123.js").write_text("// built")
    (tmp_path / "secret.txt").write_text("outside")
    monkeypatch.setattr(main, "HOME_DIR", home)
    monkeypatch.setattr(main, "OFFICE_DIR", office)
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)
    monkeypatch.setattr(main.SyncTool, "check", lambda self, service: None)  # never call Azure DevOps or Retina here
    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "data" / "t.db"), kubeconfig_dir=str(tmp_path / "ui"))
    with TestClient(create_app(settings, start_scheduler=False)) as client:
        yield client


def test_pages(api):
    assert api.get("/").text == "<p>home</p>"
    assert api.get("/home.js").text == "// js"
    assert api.get("/").headers["cache-control"] == "no-cache"  # an update shows on the next load
    assert api.get("/office/").text == "<p>office</p>"
    assert api.get("/office", follow_redirects=False).headers["location"] == "/office/"
    assert api.get("/vm", follow_redirects=False).headers["location"] == "/vm/"
    assert api.get("/office/../secret.txt").status_code == 404
    assert api.get("/office/nope.js").status_code == 404
    assert api.get("/nope.html").status_code == 404
    assert api.get("/api/nope").status_code == 404


def test_dashboard_page_is_never_stale(api):
    api.post("/api/navify/token", json={"token": "tok"})  # the page itself needs Navify (see test_vm_page_needs_navify)
    # its index.html names the current build's scripts: checked on every load, or a rebuilt UI hides behind an old copy
    page = api.get("/vm/")
    assert page.text == "<p>dashboard</p>" and page.headers["cache-control"] == "no-cache"
    assert api.get("/vm/some/route").headers["cache-control"] == "no-cache"  # falls back to index.html
    # the built scripts have the build's hash in their name: they may stay cached
    script = api.get("/vm/assets/index-abc123.js")
    assert script.text == "// built" and "cache-control" not in script.headers
    assert api.get("/vm/../secret.txt").text != "outside"


def test_vm_page_needs_navify(api):
    # without a Navify token the dashboard's page says to connect on the Home page (also when opened directly)
    assert api.get("/api/tools").json()["vm"] == {"ready": False, "needs": [{"id": "navify", "name": "Navify", "why": "Not connected"}]}
    page = api.get("/vm/")
    assert "needs its connections" in page.text and 'href="/#home"' in page.text and "dashboard" not in page.text
    assert 'location.replace("/#vm"' in page.text  # opened on its own: moves into the VM Dashboard tab
    assert api.get("/vm/assets/index-abc123.js").text == "// built"  # only the page is held back
    api.post("/api/navify/token", json={"token": "tok"})
    assert api.get("/api/tools").json()["vm"]["ready"] is True
    assert api.get("/vm/").text == "<p>dashboard</p>"


def test_credentials_saved_but_secret_never_returned(api, tmp_path):
    views = api.get("/api/credentials").json()
    assert set(views) == {"azure_devops", "retina", "codebase", "github", "anthropic", "gemini", "openai"}
    assert views["retina"]["user"] is None and views["retina"]["secret_set"] is False and views["retina"]["token_set"] is False
    assert views["retina"]["defaults"]["url"] == "https://retina.roche.com/cb/api/v3"
    assert views["azure_devops"]["defaults"] == {"url": "https://dev.azure.com/diaitads", "project": "Nexus-Automation"}
    assert views["codebase"]["complete"] is True and views["azure_devops"]["complete"] is False

    r = api.put("/api/credentials/azure_devops", json={"url": "https://dev.azure.com/team/", "project": "P", "secret": "pat-123"})
    assert r.status_code == 200
    assert r.json()["secret_set"] is True and r.json()["url"] == "https://dev.azure.com/team" and "pat-123" not in r.text
    assert "pat-123" not in api.get("/api/credentials").text

    # None keeps a saved value; the file is next to the database
    api.put("/api/credentials/azure_devops", json={"url": "https://dev.azure.com/other"})
    saved = json.loads((tmp_path / "data" / "credentials.json").read_text())
    assert saved["azure_devops"]["secret"] == "pat-123" and saved["azure_devops"]["project"] == "P"
    assert saved["azure_devops"]["url"] == "https://dev.azure.com/other"

    # "" removes a value (a field with a default goes back to it); DELETE forgets the service
    view = api.put("/api/credentials/azure_devops", json={"secret": "", "project": ""}).json()
    assert view["secret_set"] is False and view["project"] is None and view["complete"] is False
    api.put("/api/credentials/codebase", json={"branch": "dev", "path": "test/E2E"})
    assert api.get("/api/credentials").json()["codebase"]["path"] == "/test/E2E"
    assert api.delete("/api/credentials/codebase").status_code == 200
    assert api.get("/api/credentials").json()["codebase"]["branch"] is None


def test_credentials_refused(api):
    assert api.put("/api/credentials/nope", json={"secret": "x"}).status_code == 422
    assert api.put("/api/credentials/retina", json={"url": "ftp://x"}).status_code == 400
    assert api.put("/api/credentials/retina", json={"other": 1}).status_code == 422
    assert api.put("/api/credentials/azure_devops", json={"user": "me"}).status_code == 400  # not one of its fields
    assert api.put("/api/credentials/codebase", json={"secret": "x"}).status_code == 400
    # not JSON (e.g. a plain form post): FastAPI already refuses the body before the 415 check runs
    assert api.put("/api/credentials/retina", content="secret=x", headers={"content-type": "text/plain"}).status_code in (415, 422)
    # another website cannot change them (the app's same-origin check)
    r = api.put("/api/credentials/retina", json={"secret": "x"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
