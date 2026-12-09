"""The Agent Office's models: GitHub Copilot (gh sign-in or a token) and API keys, connected once on Home."""

import time

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.ai_access import AIAccess, GitHubCLI, HttpError
from app.config import Settings
from app.main import create_app


class FakeGitHub:
    """GitHub and the providers, as http_get sees them: a known token or key is accepted, anything else refused."""

    def __init__(self):
        self.calls = []
        self.down = False

    def get(self, url, headers):
        self.calls.append((url, headers))
        if self.down:
            raise HttpError("Connection failed: timed out")
        secret = " ".join(headers.values())
        if "api.github.com/user" in url:
            if "github_pat_good" in secret or "gho_from_gh" in secret:
                return {"login": "octo-tolga"}
            raise HttpError("HTTP 401: Bad credentials", 401)
        if "good-key" in secret:
            return {"data": []}
        raise HttpError("HTTP 401: invalid x-api-key", 401)


class FakeGh:
    """The GitHub CLI: `auth login` prints the code and signs in; `auth token` gives the token once signed in."""

    def __init__(self):
        self.token = None

    def run(self, args, timeout):
        return (0, self.token) if self.token else (1, "no oauth token")

    def popen(self, args, **kw):
        fake = self

        class Proc:
            returncode = 0
            stdin = type("In", (), {"write": lambda self, s: None, "flush": lambda self: None, "close": lambda self: None})()
            stdout = iter(["! First copy your one-time code: AB12-CD34\n", "Press Enter to open github.com in your browser...\n"])

            def wait(self):
                fake.token = "gho_from_gh"

            def kill(self):
                pass

        return Proc()


@pytest.fixture
def fakes(monkeypatch):
    web, gh = FakeGitHub(), FakeGh()
    real = main.AIAccess
    monkeypatch.setattr(main, "AIAccess", lambda creds: real(creds, GitHubCLI("gh", gh.run, gh.popen), web.get))
    return web, gh


@pytest.fixture
def api(tmp_path, fakes):
    settings = Settings(kubeconfigs=[], db_path=str(tmp_path / "data" / "t.db"), kubeconfig_dir=str(tmp_path / "ui"))
    with TestClient(create_app(settings, start_scheduler=False)) as client:
        yield client


def test_nothing_connected(api):
    assert api.get("/api/ai/providers").json() == {
        "copilot": {"ready": False, "login": None, "method": None},
        "anthropic": {"ready": False}, "gemini": {"ready": False}, "openai": {"ready": False}}


def test_api_keys_are_tried_and_never_returned(api, fakes):
    web, _ = fakes
    v = api.put("/api/credentials/anthropic", json={"secret": "bad-key"}).json()
    assert v["check"]["state"] == "rejected" and "refused" in v["check"]["message"] and v["ready"] is False
    v = api.put("/api/credentials/anthropic", json={"secret": "good-key"}).json()
    assert v["check"]["state"] == "ok" and v["ready"] is True
    url, headers = web.calls[-1]
    assert url.startswith("https://api.anthropic.com/v1/models") and headers["x-api-key"] == "good-key"
    api.put("/api/credentials/gemini", json={"secret": "good-key"})
    assert "generativelanguage.googleapis.com" in web.calls[-1][0] and web.calls[-1][1]["x-goog-api-key"] == "good-key"
    web.down = True
    v = api.put("/api/credentials/openai", json={"secret": "good-key"}).json()
    assert v["check"]["state"] == "unreachable" and v["ready"] is True  # offline now: the key may well be fine
    providers = api.get("/api/ai/providers").json()
    assert providers["anthropic"] == {"ready": True} and providers["gemini"] == {"ready": True}
    assert "good-key" not in api.get("/api/credentials").text
    assert api.app.state.ai_access.api_key("anthropic") == "good-key"  # for the runner, in the backend
    assert api.put("/api/credentials/openai", json={"user": "x"}).status_code == 400  # only its key


def test_copilot_token(api, fakes):
    v = api.put("/api/credentials/github", json={"secret": "ghp_classic"}).json()
    assert v["check"]["state"] == "rejected" and "fine-grained" in v["check"]["message"]
    v = api.put("/api/credentials/github", json={"secret": "github_pat_good"}).json()
    assert v["check"] == {"state": "ok", "message": "Signed in as octo-tolga", "checked_at": v["check"]["checked_at"]}
    assert v["login"] == "octo-tolga" and v["ready"] is True
    assert api.get("/api/ai/providers").json()["copilot"] == {"ready": True, "login": "octo-tolga", "method": "token"}
    assert api.app.state.ai_access.copilot_token() == "github_pat_good"
    assert api.put("/api/credentials/github", json={"method": "gh"}).status_code == 422  # set by the backend only


def wait_sign_in(api):
    for _ in range(100):
        status = api.get("/api/github/status").json()
        if status["sign_in"]["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("the sign-in did not finish")


def test_sign_in_with_github(api, fakes):
    _, gh = fakes
    assert api.get("/api/github/status").json()["available"] is True
    api.post("/api/github/login", json={})
    status = wait_sign_in(api)
    assert status["sign_in"]["state"] == "done" and status["sign_in"]["code"] == "AB12-CD34"
    assert status["sign_in"]["url"] == "https://github.com/login/device"
    assert status["method"] == "gh" and status["login"] == "octo-tolga"
    view = api.get("/api/credentials").json()["github"]
    assert view["ready"] is True and view["secret_set"] is False  # gh keeps the token; nothing secret saved here
    assert api.app.state.ai_access.copilot_token() == "gho_from_gh"
    assert "gho_from_gh" not in api.get("/api/github/status").text

    gh.token = None  # signed out of gh elsewhere: "Check again" says so
    v = api.post("/api/credentials/github/check", json={}).json()
    assert v["check"]["state"] == "rejected" and "sign in again" in v["check"]["message"]


def test_sign_in_needs_gh(api, monkeypatch):
    monkeypatch.setattr(GitHubCLI, "exe", property(lambda self: None))
    r = api.post("/api/github/login", json={})
    assert r.status_code == 409 and "winget install --id GitHub.cli" in r.json()["detail"]
    assert api.get("/api/github/status").json()["available"] is False
