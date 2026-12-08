"""Credentials for the team's tools (Azure DevOps, Retina, the codebase), entered once on the Home page.

They stay on this computer, in data/credentials.json next to the history database (git ignores data/). The secret
part is never sent back to the browser: the API only says whether one is saved. The Navify token is not here: it has
its own file and endpoints (see navify.py), which the Home page uses as well.

No tool reads these yet; the Retina, Azure DevOps and codebase integrations come later and will read them from here.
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
Service = Literal["azure_devops", "retina", "codebase"]
SERVICES: tuple[str, ...] = ("azure_devops", "retina", "codebase")


class CredentialIn(BaseModel):
    """What the Home page sends for one service. secret: None keeps the saved one, "" removes it."""

    model_config = {"extra": "forbid"}
    url: Optional[str] = Field(None, max_length=500)
    user: Optional[str] = Field(None, max_length=200)
    secret: Optional[str] = Field(None, max_length=20_000)


class CredentialView(BaseModel):
    """What the browser may see: never the secret itself."""

    url: Optional[str] = None
    user: Optional[str] = None
    secret_set: bool = False
    saved_at: Optional[str] = None


def check_url(url: Optional[str]) -> Optional[str]:
    """An http(s) address, or None. Raises ValueError for anything else."""
    url = (url or "").strip()
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("The address must start with https:// (or http://).")
    return url


class Credentials:
    def __init__(self, path: Optional[Path]):
        """path: the JSON file; None keeps everything in memory only (tests)."""
        self._path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        if not self._path or not self._path.is_file():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("cannot read %s: %s", self._path, e)
            return {}
        return {k: v for k, v in raw.items() if k in SERVICES and isinstance(v, dict)} if isinstance(raw, dict) else {}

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

    def views(self) -> dict[str, CredentialView]:
        with self._lock:
            return {s: self._view(self._data.get(s, {})) for s in SERVICES}

    @staticmethod
    def _view(entry: dict) -> CredentialView:
        return CredentialView(url=entry.get("url"), user=entry.get("user"), secret_set=bool(entry.get("secret")),
                              saved_at=entry.get("saved_at"))

    def set(self, service: str, body: CredentialIn) -> CredentialView:
        url = check_url(body.url)
        with self._lock:
            entry = dict(self._data.get(service, {}))
            entry["url"] = url
            entry["user"] = (body.user or "").strip() or None
            if body.secret is not None:
                entry["secret"] = body.secret.strip() or None
            entry["saved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._data[service] = entry
            self._save()
            return self._view(entry)

    def forget(self, service: str) -> None:
        with self._lock:
            if self._data.pop(service, None) is not None:
                self._save()

    def secret(self, service: str) -> Optional[str]:
        """For the backend's own use (the integrations to come). Never return this to the browser."""
        with self._lock:
            return self._data.get(service, {}).get("secret")
