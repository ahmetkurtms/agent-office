"""Cloudflare Access sign-in (Retina is behind it), with Cloudflare's own command-line tool, cloudflared.

The browser does not let this app read retina.roche.com's CF_Authorization cookie, so instead:
- `cloudflared access login <app>` opens the user's browser once to sign in; cloudflared keeps the token on this computer
  (in ~/.cloudflared), like kubelogin does for the clusters;
- `cloudflared access token -app=<app>` gives that token whenever it is needed, without the browser, until it expires.
Retina accepts it in the cf-access-token header, as it does the cookie's value.

Nothing here is saved by this app: the token stays in cloudflared's own store and is only kept in memory here.
Install cloudflared once: winget install --id Cloudflare.cloudflared
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

from .navify import token_expiry

log = logging.getLogger(__name__)

INSTALL = "winget install --id Cloudflare.cloudflared"
TOKEN_TIMEOUT = 20  # seconds for `access token` (reads cloudflared's store; no browser)
LOGIN_TIMEOUT = 300  # seconds to finish signing in, in the browser
RENEW_BEFORE = timedelta(minutes=2)  # a token this close to its end is asked for again
RETRY_AFTER = 30  # seconds before cloudflared is asked again after it had no token
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: no console window flashing up
URL_RE = re.compile(r"https://\S+")


def find_cloudflared() -> Optional[str]:
    """cloudflared on PATH, or where its installers put it (the running app may predate the PATH change)."""
    found = shutil.which("cloudflared")
    if found:
        return found
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "cloudflared" / "cloudflared.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "cloudflared" / "cloudflared.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe",
        Path("/usr/local/bin/cloudflared"), Path("/opt/homebrew/bin/cloudflared"),
    ]
    return next((str(p) for p in candidates if p.is_file()), None)


def app_of(url: str) -> str:
    """The Access application for an address: its scheme and host (https://retina.roche.com)."""
    parsed = urlparse(url or "")
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""


def _iso(t: Optional[datetime]) -> Optional[str]:
    return t.isoformat(timespec="seconds").replace("+00:00", "Z") if t else None


def _run(args: list[str], timeout: float) -> tuple[int, str]:
    done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


class CloudflareAccess:
    def __init__(self, exe: Optional[str] = None, run: Callable[[list[str], float], tuple[int, str]] = _run,
                 popen: Callable[..., subprocess.Popen] = subprocess.Popen):
        """exe: the cloudflared program (found when None). run/popen: replaced in tests."""
        self._exe = exe
        self._run, self._popen = run, popen
        self._lock = threading.Lock()
        self._tokens: dict[str, tuple[str, Optional[datetime]]] = {}  # app -> (token, when it ends)
        self._missed: dict[str, float] = {}  # app -> when cloudflared last had no token for it
        self._login: dict = {"state": "idle", "app": None, "url": None, "message": None}

    @property
    def exe(self) -> Optional[str]:
        if not self._exe:
            self._exe = find_cloudflared()  # installed while the app runs: found on the next look
        return self._exe

    # ---- the token

    def token(self, app: str, fresh: bool = False) -> Optional[str]:
        """A token for `app` that is good for a while yet, or None (not signed in, or the sign-in expired)."""
        if not app or not self.exe:
            return None
        now = datetime.now(timezone.utc)
        with self._lock:
            cached = self._tokens.get(app)
            if cached and not fresh and (cached[1] is None or cached[1] - RENEW_BEFORE > now):
                return cached[0]
            if not fresh and time.monotonic() - self._missed.get(app, -1e9) < RETRY_AFTER:
                return None
        try:
            code, out = self._run([self.exe, "access", "token", f"-app={app}"], TOKEN_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("cloudflared access token failed: %s", e)
            code, out = 1, ""
        token = out.strip().splitlines()[-1].strip() if code == 0 and out.strip() else ""
        ends = token_expiry(token) if token.count(".") == 2 else None
        with self._lock:
            if token.count(".") != 2 or (ends and ends <= now):
                self._tokens.pop(app, None)
                self._missed[app] = time.monotonic()
                return None
            self._tokens[app] = (token, ends)
            self._missed.pop(app, None)
            return token

    def expires_at(self, app: str) -> Optional[str]:
        with self._lock:
            cached = self._tokens.get(app)
        return _iso(cached[1]) if cached else None

    # ---- signing in (opens the browser)

    def login_status(self) -> dict:
        with self._lock:
            return dict(self._login)

    def start_login(self, app: str, on_done: Callable[[], None]) -> dict:
        """Starts `cloudflared access login` in the background; on_done() runs once a token is there."""
        if not self.exe:
            raise RuntimeError(f"cloudflared is not installed. Install it once ({INSTALL}), then try again.")
        with self._lock:
            if self._login["state"] == "running":
                return dict(self._login)
            self._login = {"state": "running", "app": app, "url": None,
                           "message": "Finish signing in in the browser window that opened."}
        threading.Thread(target=self._login_worker, args=(app, on_done), name="cloudflared-login", daemon=True).start()
        return self.login_status()

    def _set(self, **changes) -> None:
        with self._lock:
            self._login.update(changes)

    def _login_worker(self, app: str, on_done: Callable[[], None]) -> None:
        lines: list[str] = []
        try:
            proc = self._popen([self.exe, "access", "login", app], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                               creationflags=NO_WINDOW)
            timer = threading.Timer(LOGIN_TIMEOUT, proc.kill)
            timer.start()
            try:
                for line in proc.stdout:  # the sign-in address comes first: shown on Home if the browser did not open
                    lines.append(line.strip())
                    match = URL_RE.search(line)
                    if match and not self.login_status()["url"] and "cdn-cgi/access" in match.group(0):
                        self._set(url=match.group(0))
                proc.wait()
            finally:
                timer.cancel()
        except (OSError, subprocess.SubprocessError) as e:
            self._set(state="failed", message=f"cloudflared could not be started: {e}")
            return
        if self.token(app, fresh=True):
            try:  # first, so that whoever sees "done" also sees what follows from it (the connection tried again)
                on_done()
            except Exception:  # noqa: BLE001 - the sign-in itself worked
                log.exception("after the Cloudflare sign-in")
            self._set(state="done", message="Signed in to Cloudflare.")
            return
        why = next((l for l in reversed(lines) if l), "") or "no token came back"
        self._set(state="failed", message=f"The Cloudflare sign-in did not finish ({why[:200]}). Try again.")
