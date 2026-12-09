"""Test Case Sync, served at /sync/: the Allure <-> RETINA sync dashboard in test-case-sync/ next to this app.

It runs inside this server (it needs only Python's standard library) in its "managed" mode: it does not ask for
credentials itself but uses the connections saved on the Home page (credentials.py), Azure DevOps, Retina and the
codebase, and is given them again whenever they change. The same package still runs on its own with its run.bat.

The Home page's Save tries a new Azure DevOps or Retina secret once, with the sync tool's own clients, so a typo
shows there and not later inside the tool.
"""

from __future__ import annotations

import importlib
import logging
import sys
from pathlib import Path
from types import ModuleType
from typing import Optional

from .config import HUB_ROOT
from .credentials import CheckState, Credentials

log = logging.getLogger(__name__)

SYNC_DIR = HUB_ROOT / "test-case-sync"
PACKAGE = "retina_sync_dashboard"
CHECK_TIMEOUT = 20  # seconds: one try, so that Save answers quickly
TRANSIENT = (429, 500, 502, 503, 504)


def _load(folder: Path) -> Optional[tuple[ModuleType, ModuleType]]:
    """The package's server and clients modules, or None when the folder is not there."""
    if not (folder / PACKAGE / "__init__.py").is_file():
        return None
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    return importlib.import_module(f"{PACKAGE}.server"), importlib.import_module(f"{PACKAGE}.clients")


class SyncTool:
    def __init__(self, credentials: Credentials, folder: Path = SYNC_DIR):
        self.credentials = credentials
        modules = None
        try:
            modules = _load(folder)
        except Exception:  # noqa: BLE001 - the rest of the app works without it
            log.exception("cannot load Test Case Sync from %s", folder)
        self.available = modules is not None
        if modules:
            self.server, self.clients = modules
            self.settings = self.server.Settings(managed=True)
            self.service = self.server.SyncService(self.settings)
            self.apply()

    def apply(self) -> None:
        """Gives the sync tool the saved connections (what is not saved is empty: it never uses its env vars)."""
        if not self.available:
            return
        azdo, retina, code = (self.credentials.resolved(s) for s in ("azure_devops", "retina", "codebase"))
        self.service.set_connections(
            azdo_org=azdo["url"], azdo_project=azdo["project"], azdo_pat=azdo["secret"] or "",
            retina_api=retina["url"], retina_auth=self._retina_auth(retina), cf_access_token=retina["cf_token"] or "",
            code_repo=code["repo"], code_branch=code["branch"], code_path=code["path"],
        )

    def _retina_auth(self, retina: dict) -> Optional[str]:
        return self.clients.RetinaClient.auth_from(retina["user"] or "", retina["secret"] or "", retina["token"] or "")

    # ---- trying a saved secret

    def check(self, service: str) -> Optional[tuple[CheckState, str]]:
        """Tries the saved connection once and keeps the outcome. None: nothing to try (not complete, or not a
        service this tool checks)."""
        if not self.available or service not in ("azure_devops", "retina") or not self.credentials.complete(service):
            return None
        values = self.credentials.resolved(service)
        try:
            if service == "azure_devops":
                client = self.clients.AzureDevOpsClient(values["url"], values["project"], values["secret"])
            else:
                client = self.clients.RetinaClient(values["url"], self._retina_auth(values), self.settings.ca_bundle,
                                                   cf_access_token=values["cf_token"] or "")
            client.verify(timeout=CHECK_TIMEOUT, attempts=1)
            outcome: tuple[CheckState, str] = ("ok", "Connected")
        except self.clients.ClientError as e:
            transient = e.status in TRANSIENT or str(e).startswith("Connection failed")
            outcome = ("unreachable", f"Saved, but it could not be checked now: {e}") if transient else ("rejected", str(e))
        except Exception as e:  # noqa: BLE001 - e.g. a malformed address
            outcome = ("rejected", str(e))
        self.credentials.record_check(service, values, *outcome)
        return outcome

    # ---- requests to /sync/...

    def handle(self, method: str, path: str, content_type: str = "", body: bytes = b""):
        """path: below /sync, with its query ("/api/config?x=1"). Returns the package's Reply."""
        return self.server.dispatch(self.service, self.settings, method, path, content_type, body)
