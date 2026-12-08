"""The pages around the dashboard (Home at /, Agent Office at /office/) and the tools' credentials."""

import json

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings
from app.main import create_app


@pytest.fixture
def api(tmp_path, monkeypatch):
    home, office = tmp_path / "home", tmp_path / "office"
    home.mkdir()
    office.mkdir()
    (home / "index.html").write_text("<p>home</p>")
    (home / "home.js").write_text("// js")
    (office / "index.html").write_text("<p>office</p>")
    (tmp_path / "secret.txt").write_text("outside")
    monkeypatch.setattr(main, "HOME_DIR", home)
    monkeypatch.setattr(main, "OFFICE_DIR", office)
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


def test_credentials_saved_but_secret_never_returned(api, tmp_path):
    views = api.get("/api/credentials").json()
    assert set(views) == {"azure_devops", "retina", "codebase"}
    assert views["retina"] == {"url": None, "user": None, "secret_set": False, "saved_at": None}

    r = api.put("/api/credentials/azure_devops", json={"url": "https://dev.azure.com/team", "user": "me", "secret": "pat-123"})
    assert r.status_code == 200
    assert r.json()["secret_set"] is True and "pat-123" not in r.text
    assert "pat-123" not in api.get("/api/credentials").text

    # secret None keeps the saved one; the file is next to the database
    api.put("/api/credentials/azure_devops", json={"url": "https://dev.azure.com/other"})
    saved = json.loads((tmp_path / "data" / "credentials.json").read_text())
    assert saved["azure_devops"]["secret"] == "pat-123" and saved["azure_devops"]["url"] == "https://dev.azure.com/other"

    # "" removes the secret; DELETE forgets the service
    assert api.put("/api/credentials/azure_devops", json={"secret": ""}).json()["secret_set"] is False
    api.put("/api/credentials/codebase", json={"secret": "tok"})
    assert api.delete("/api/credentials/codebase").status_code == 200
    assert api.get("/api/credentials").json()["codebase"]["secret_set"] is False


def test_credentials_refused(api):
    assert api.put("/api/credentials/nope", json={"secret": "x"}).status_code == 422
    assert api.put("/api/credentials/retina", json={"url": "ftp://x"}).status_code == 400
    assert api.put("/api/credentials/retina", json={"other": 1}).status_code == 422
    # not JSON (e.g. a plain form post): FastAPI already refuses the body before the 415 check runs
    assert api.put("/api/credentials/retina", content="secret=x", headers={"content-type": "text/plain"}).status_code in (415, 422)
    # another website cannot change them (the app's same-origin check)
    r = api.put("/api/credentials/retina", json={"secret": "x"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
