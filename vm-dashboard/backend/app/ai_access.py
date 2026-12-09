"""The Agent Office's access to AI models, connected once on the Home page.

1. GitHub Copilot (main route): the agents use Claude, Gemini and GPT models through the user's Copilot licence, with
   GitHub's Copilot SDK. It accepts the GitHub CLI's sign-in (gh) and fine-grained personal access tokens
   (github_pat_..., with the "Copilot Requests" permission); classic ghp_ tokens are not accepted.
   - "Sign in with GitHub" runs `gh auth login --web`: the user types a one-time code at github.com/login/device, and
     gh keeps the token in its own store (the system keychain). Nothing secret is saved by this app then.
   - or a pasted personal access token, saved in credentials.json like the other connections.
2. API keys (fallback): Anthropic (Claude), Google (Gemini), OpenAI (ChatGPT).

Saving one tries it once (GitHub: who is this?; the providers: list the models) and keeps the outcome, as for
Azure DevOps and Retina. The agent runner (not built yet) asks providers() what is connected and copilot_token() /
api_key() for the secrets; the browser never gets them.
Install the GitHub CLI once: winget install --id GitHub.cli
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from .credentials import AI_KEYS, NAMES, CheckState, Credentials

log = logging.getLogger(__name__)

INSTALL = "winget install --id GitHub.cli"
CHECK_TIMEOUT = 20
LOGIN_TIMEOUT = 600  # seconds to type the code at github.com and approve
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CODE_RE = re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b")
DEVICE_URL = "https://github.com/login/device"
USER_AGENT = "ultracu"

# How each API key is tried: a call that lists the provider's models (cheap, changes nothing)
KEY_CHECKS: dict[str, tuple[str, Callable[[str], dict]]] = {
    "anthropic": ("https://api.anthropic.com/v1/models?limit=1",
                  lambda key: {"x-api-key": key, "anthropic-version": "2023-06-01"}),
    "openai": ("https://api.openai.com/v1/models", lambda key: {"Authorization": f"Bearer {key}"}),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", lambda key: {"x-goog-api-key": key}),
}


class HttpError(Exception):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def http_get(url: str, headers: dict[str, str], timeout: float = CHECK_TIMEOUT) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        try:
            detail = (json.loads(detail).get("error") or {}).get("message") or json.loads(detail).get("message") or detail
        except (ValueError, AttributeError):
            pass
        raise HttpError(f"HTTP {e.code}: {detail}".strip(), e.code) from e
    except (urllib.error.URLError, OSError) as e:
        raise HttpError(f"Connection failed: {getattr(e, 'reason', e)}") from e
    try:
        return json.loads(body or b"{}")
    except ValueError as e:
        raise HttpError("The answer was not JSON (a proxy or sign-in page in between?).") from e


LOCAL = 0  # an HttpError status for what this app finds itself, without asking: shown as it is


def _verdict(e: HttpError, name: str) -> tuple[CheckState, str]:
    if e.status == LOCAL:
        return "rejected", str(e)
    if e.status is None or e.status == 429 or e.status >= 500:
        return "unreachable", f"Saved, but {name} could not be reached now: {e}"
    if e.status in (401, 403):
        return "rejected", f"{name} refused it ({e})."
    return "rejected", f"{name} answered {e}"


def find_gh() -> Optional[str]:
    found = shutil.which("gh")
    if found:
        return found
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "GitHub CLI" / "gh.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "gh.exe",
        Path("/usr/local/bin/gh"), Path("/opt/homebrew/bin/gh"),
    ]
    return next((str(p) for p in candidates if p.is_file()), None)


def _run(args: list[str], timeout: float) -> tuple[int, str]:
    done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    return done.returncode, (done.stdout or "").strip()


class GitHubCLI:
    """The GitHub CLI's sign-in: started from Home, its token read back with `gh auth token`."""

    def __init__(self, exe: Optional[str] = None, run: Callable[[list[str], float], tuple[int, str]] = _run,
                 popen: Callable[..., subprocess.Popen] = subprocess.Popen):
        self._exe, self._run, self._popen = exe, run, popen
        self._lock = threading.Lock()
        self._login: dict = {"state": "idle", "code": None, "url": None, "message": None}

    @property
    def exe(self) -> Optional[str]:
        if not self._exe:
            self._exe = find_gh()  # installed while the app runs: found on the next look
        return self._exe

    def token(self) -> Optional[str]:
        """The signed-in user's token, kept by gh (None when not signed in)."""
        if not self.exe:
            return None
        try:
            code, out = self._run([self.exe, "auth", "token", "--hostname", "github.com"], CHECK_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return None
        token = out.splitlines()[-1].strip() if code == 0 and out else ""
        return token or None

    def login_status(self) -> dict:
        with self._lock:
            return dict(self._login)

    def _set(self, **changes) -> None:
        with self._lock:
            self._login.update(changes)

    def start_login(self, on_done: Callable[[], None]) -> dict:
        if not self.exe:
            raise RuntimeError(f"The GitHub CLI (gh) is not installed. Install it once ({INSTALL}), then try again.")
        with self._lock:
            if self._login["state"] == "running":
                return dict(self._login)
            self._login = {"state": "running", "code": None, "url": DEVICE_URL,
                           "message": "Starting the GitHub sign-in…"}
        threading.Thread(target=self._worker, args=(on_done,), name="gh-login", daemon=True).start()
        return self.login_status()

    def _worker(self, on_done: Callable[[], None]) -> None:
        lines: list[str] = []
        try:
            proc = self._popen([self.exe, "auth", "login", "--hostname", "github.com", "--web", "--git-protocol", "https"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
            timer = threading.Timer(LOGIN_TIMEOUT, proc.kill)
            timer.start()
            try:
                try:  # "Press Enter to open github.com in your browser..."
                    proc.stdin.write("\n")
                    proc.stdin.flush()
                    proc.stdin.close()
                except (OSError, ValueError):
                    pass
                for line in proc.stdout:
                    lines.append(line.strip())
                    match = CODE_RE.search(line)
                    if match and not self.login_status()["code"]:
                        self._set(code=match.group(1),
                                  message="Type this code on GitHub's page (it opens in your browser), then approve.")
                proc.wait()
            finally:
                timer.cancel()
        except (OSError, subprocess.SubprocessError) as e:
            self._set(state="failed", message=f"The GitHub CLI could not be started: {e}")
            return
        if proc.returncode == 0 and self.token():
            try:  # first, so that whoever sees "done" also sees what follows from it (the connection tried again)
                on_done()
            except Exception:  # noqa: BLE001 - the sign-in itself worked
                log.exception("after the GitHub sign-in")
            self._set(state="done", message="Signed in to GitHub.")
            return
        why = next((l for l in reversed(lines) if l), "") or "no token came back"
        self._set(state="failed", message=f"The GitHub sign-in did not finish ({why[:200]}). Try again.")


class AIAccess:
    def __init__(self, credentials: Credentials, gh: Optional[GitHubCLI] = None,
                 get: Callable[[str, dict[str, str]], dict] = http_get):
        self.credentials = credentials
        self.gh = gh or GitHubCLI()
        self._get = get

    # ---- for the agent runner (backend only: never send these to the browser)

    def copilot_token(self) -> Optional[str]:
        """For the Copilot SDK (its github_token option): a pasted token wins, else the GitHub CLI's sign-in."""
        github = self.credentials.resolved("github")
        if github["secret"]:
            return github["secret"]
        return self.gh.token() if github["method"] == "gh" else None

    def api_key(self, provider: str) -> Optional[str]:
        return self.credentials.resolved(provider)["secret"] if provider in AI_KEYS else None

    def providers(self) -> dict:
        """What the Agent Office can use: ready = saved and not refused when last tried."""
        views = self.credentials.views()
        github = views["github"]
        result = {"copilot": {"ready": github["ready"], "login": github["login"],
                              "method": "token" if github["secret_set"] else github["method"]}}
        result.update({p: {"ready": views[p]["ready"]} for p in AI_KEYS})
        return result

    # ---- trying a saved connection

    def check(self, service: str) -> Optional[tuple[CheckState, str]]:
        if service not in ("github", *AI_KEYS) or not self.credentials.complete(service):
            return None
        values = self.credentials.resolved(service)
        login = None
        try:
            if service == "github":
                token = self.copilot_token()
                if not token:
                    raise HttpError("The GitHub CLI has no sign-in any more: sign in again.", LOCAL)
                if token.startswith("ghp_"):
                    raise HttpError("Classic tokens (ghp_) cannot use Copilot: create a fine-grained token "
                                    "(github_pat_) with the Copilot Requests permission.", LOCAL)
                login = self._get("https://api.github.com/user", {"Authorization": f"Bearer {token}",
                                                                  "Accept": "application/vnd.github+json"}).get("login")
                outcome: tuple[CheckState, str] = ("ok", f"Signed in as {login}" if login else "Connected")
            else:
                url, headers = KEY_CHECKS[service]
                self._get(url, headers(values["secret"]))
                outcome = ("ok", "Connected")
        except HttpError as e:
            outcome = _verdict(e, NAMES[service])
        self.credentials.record_check(service, values, *outcome)
        if login:
            self.credentials.set_field("github", "login", login)
            self.credentials.record_check(service, self.credentials.resolved(service), *outcome)
        return outcome

    # ---- "Sign in with GitHub"

    def github_status(self) -> dict:
        github = self.credentials.resolved("github")
        return {"available": bool(self.gh.exe), "install": INSTALL, "method": github["method"],
                "login": github["login"], "sign_in": self.gh.login_status()}

    def github_login(self) -> dict:
        def signed_in() -> None:
            self.credentials.set_field("github", "method", "gh")
            self.check("github")

        self.gh.start_login(signed_in)
        return self.github_status()
