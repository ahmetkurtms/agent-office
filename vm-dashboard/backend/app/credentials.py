"""Connections for the team's tools (Azure DevOps, Retina, the codebase), entered once on the Home page.

They stay on this computer, in data/credentials.json next to the history database (git ignores data/). The secrets
are never sent back to the browser: the API only says whether each one is saved. The Navify token is not here: it has
its own file and endpoints (see navify.py), which the Home page uses as well.

Test Case Sync (sync_tool.py) reads them from here, so it never asks for them itself. So will the Agent Office's agents
(ai_access.py): GitHub Copilot (Claude, Gemini, GPT through the user's Copilot licence), with Anthropic, Google and
OpenAI API keys as the fallback. Each service lists its fields
in SPEC: an address or name with a default (the team's own Azure DevOps and Retina), and the secrets. When a secret is
saved the backend tries it once with the service and keeps the outcome (`check`): a refused one keeps the tool locked.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

FILE_NAME = "credentials.json"
Service = Literal["azure_devops", "retina", "codebase", "github", "anthropic", "gemini", "openai"]
SERVICES: tuple[str, ...] = ("azure_devops", "retina", "codebase", "github", "anthropic", "gemini", "openai")
NAMES = {"azure_devops": "Azure DevOps", "retina": "Retina", "codebase": "Codebase", "github": "GitHub Copilot",
         "anthropic": "Anthropic (Claude)", "gemini": "Google (Gemini)", "openai": "OpenAI (ChatGPT)"}
AI_KEYS = ("anthropic", "gemini", "openai")

# field -> (kind, default). kind: url (http/https address), text, or secret (write-only).
SPEC: dict[str, dict[str, tuple[str, Optional[str]]]] = {
    "azure_devops": {
        "url": ("url", "https://dev.azure.com/diaitads"),  # the organization
        "project": ("text", "Nexus-Automation"),
        "secret": ("secret", None),  # personal access token: Build, Code and Test Management (Read)
    },
    "retina": {
        "url": ("url", "https://retina.roche.com/cb/api/v3"),  # the Codebeamer REST API
        "user": ("text", None),
        "secret": ("secret", None),  # the user's password
        "token": ("secret", None),  # or CB_AUTH_TOKEN: base64 of user:password, instead of the two above
        "cf_token": ("secret", None),  # CF_Authorization cookie, when Retina is behind Cloudflare Access
        # "cloudflared": signed in to Cloudflare Access with cloudflared (cfaccess.py), which gives the token from then
        # on. Set by the backend after that sign-in, never by the form; a pasted cf_token wins over it.
        "cf_mode": ("text", None),
    },
    "codebase": {  # read from Azure DevOps with its token: nothing secret of its own
        "repo": ("text", "nxa-test-automation"),
        "branch": ("text", "main"),
        "path": ("text", "/test/E2E"),
    },
    # The Agent Office's models. GitHub Copilot: signed in with the GitHub CLI (method "gh": gh keeps the token, nothing
    # secret here) or a fine-grained personal access token with the Copilot Requests permission (secret).
    "github": {
        "secret": ("secret", None),
        "method": ("text", None),  # "gh" after "Sign in with GitHub"; set by the backend, never by the form
        "login": ("text", None),  # the GitHub user name, as GitHub reported it; set by the backend
    },
    # API keys, used when Copilot cannot be (fallback)
    "anthropic": {"secret": ("secret", None)},
    "gemini": {"secret": ("secret", None)},
    "openai": {"secret": ("secret", None)},
}

CheckState = Literal["ok", "rejected", "unreachable"]


class CredentialIn(BaseModel):
    """What the Home page sends for one service. For every field: None keeps what is saved, "" removes it (a field
    with a default goes back to the default). Only the service's own fields (SPEC) may be given."""

    model_config = {"extra": "forbid"}
    url: Optional[str] = Field(None, max_length=500)
    user: Optional[str] = Field(None, max_length=200)
    project: Optional[str] = Field(None, max_length=200)
    repo: Optional[str] = Field(None, max_length=200)
    branch: Optional[str] = Field(None, max_length=200)
    path: Optional[str] = Field(None, max_length=500)
    secret: Optional[str] = Field(None, max_length=20_000)
    token: Optional[str] = Field(None, max_length=20_000)
    cf_token: Optional[str] = Field(None, max_length=20_000)


def check_url(url: Optional[str]) -> Optional[str]:
    """An http(s) address, or None. Raises ValueError for anything else."""
    url = (url or "").strip()
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("The address must start with https:// (or http://).")
    return url.rstrip("/")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Credentials:
    def __init__(self, path: Optional[Path]):
        """path: the JSON file; None keeps everything in memory only (tests)."""
        self._path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict] = self._load()
        self.on_change = lambda service: None  # set by the app: a tool that uses them picks up the change

    def _load(self) -> dict[str, dict]:
        if not self._path or not self._path.is_file():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("cannot read %s: %s", self._path, e)
            return {}
        if not isinstance(raw, dict):
            return {}
        # only the fields each service has now (an older file may hold others)
        return {s: {k: v for k, v in raw[s].items() if k in SPEC[s] or k in ("saved_at", "check")}
                for s in SERVICES if isinstance(raw.get(s), dict)}

    def _save(self) -> None:
        if not self._path:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)  # only this user may read it (no effect on Windows)
        except OSError:
            pass
        os.replace(tmp, self._path)

    # ---- what the browser may see

    def views(self) -> dict[str, dict]:
        with self._lock:
            return {s: self._view(s, self._data.get(s, {})) for s in SERVICES}

    @staticmethod
    def _view(service: str, entry: dict) -> dict:
        """Saved addresses and names, defaults, and for each secret only whether it is saved."""
        view: dict = {"defaults": {}, "saved_at": entry.get("saved_at"), "check": entry.get("check")}
        for name, (kind, default) in SPEC[service].items():
            if kind == "secret":
                view[f"{name}_set"] = bool(entry.get(name))
            else:
                view[name] = entry.get(name)
                view["defaults"][name] = default
        view["complete"] = _complete(service, entry)
        view["ready"] = view["complete"] and (entry.get("check") or {}).get("state") != "rejected"
        return view

    # ---- changes from the Home page

    def set(self, service: str, body: CredentialIn) -> dict:
        given = body.model_dump(exclude_none=True)
        unknown = sorted(set(given) - set(SPEC[service]))
        if unknown:
            raise ValueError(f"{NAMES[service]} has no field {', '.join(unknown)}.")
        with self._lock:
            entry = dict(self._data.get(service, {}))
            before = {k: entry.get(k) for k in SPEC[service]}
            for name, value in given.items():
                kind = SPEC[service][name][0]
                if kind == "url":
                    value = check_url(value)
                elif (service, name) == ("retina", "secret"):
                    value = value if value.strip() else None  # a password: its spaces may be part of it
                else:
                    value = value.strip() or None
                if value and (service, name) == ("codebase", "path") and not value.startswith("/"):
                    value = "/" + value
                entry[name] = value
            entry = {k: v for k, v in entry.items() if v is not None}
            if {k: entry.get(k) for k in SPEC[service]} != before:
                entry.pop("check", None)  # changed: what the service said about the old values no longer holds
            entry["saved_at"] = _now()
            self._data[service] = entry
            self._save()
            view = self._view(service, entry)
        self.on_change(service)
        return view

    def set_field(self, service: str, name: str, value: Optional[str]) -> None:
        """For the backend's own fields (retina cf_mode): no form, no check reset."""
        with self._lock:
            entry = dict(self._data.get(service, {}))
            if value is None:
                entry.pop(name, None)
            else:
                entry[name] = value
            if entry.get(name) == (self._data.get(service) or {}).get(name):
                return
            entry.setdefault("saved_at", _now())
            self._data[service] = entry
            self._save()
        self.on_change(service)

    def forget(self, service: str) -> None:
        with self._lock:
            if self._data.pop(service, None) is None:
                return
            self._save()
        self.on_change(service)

    def record_check(self, service: str, tried: dict, state: CheckState, message: str) -> None:
        """Keeps what the service said to `tried` (resolved values), unless they were changed in the meantime."""
        with self._lock:
            entry = self._data.get(service)
            if entry is None or self._resolved(service, entry) != tried:
                return
            entry["check"] = {"state": state, "message": message, "checked_at": _now()}
            self._save()

    # ---- for the backend's own use (Test Case Sync): never return these to the browser

    def resolved(self, service: str) -> dict:
        """Every field of the service: the saved value, else its default (secrets: None when not saved)."""
        with self._lock:
            return self._resolved(service, self._data.get(service, {}))

    @staticmethod
    def _resolved(service: str, entry: dict) -> dict:
        return {name: entry.get(name) or default for name, (_, default) in SPEC[service].items()}

    def complete(self, service: str) -> bool:
        """Saved well enough to try: the secrets the service needs are there."""
        with self._lock:
            return _complete(service, self._data.get(service, {}))

    def ready(self, service: str) -> bool:
        """Complete, and the service did not refuse it the last time it was tried."""
        with self._lock:
            return self._view(service, self._data.get(service, {}))["ready"]

    def check(self, service: str) -> Optional[dict]:
        with self._lock:
            return (self._data.get(service) or {}).get("check")

    def secret(self, service: str) -> Optional[str]:
        with self._lock:
            return self._data.get(service, {}).get("secret")


def _complete(service: str, entry: dict) -> bool:
    if service == "azure_devops":
        return bool(entry.get("secret"))
    if service == "retina":
        return bool(entry.get("user") and entry.get("secret")) or bool(entry.get("token"))
    if service == "github":
        return bool(entry.get("secret")) or entry.get("method") == "gh"
    if service in AI_KEYS:
        return bool(entry.get("secret"))
    return True  # codebase: its defaults will do
