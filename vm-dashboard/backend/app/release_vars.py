"""Release variables: values read from a variable group in Azure DevOps' Library (Pipelines > Library), such as the
ACU and Language Pack versions and dates of each release in nxa-vnv-release-variables.

Read with the Azure DevOps connection saved on the Home page (its token needs Variable Groups (Read)). Only the
variables named in the settings (release_variables) are shown, under their display names. A secret variable's value
never leaves Azure DevOps (its API returns it empty): it shows as secret.
"""

from __future__ import annotations

import base64
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field

TIMEOUT = 20  # seconds
USER_AGENT = "vm-dashboard"

ErrorKind = Literal["not_connected", "rejected", "forbidden", "not_found", "unreachable"]


class ReleaseVarsError(Exception):
    def __init__(self, kind: ErrorKind, message: str):
        super().__init__(message)
        self.kind = kind


class ReleaseVariable(BaseModel):
    release: str  # e.g. v1.1
    label: str  # e.g. ACU version
    name: str  # the variable's name in the group, e.g. r1_1_acuSoftwareVersion
    found: bool = False  # the group has it
    secret: bool = False  # a secret variable: Azure DevOps never returns its value
    value: Optional[str] = None


class ReleaseVariables(BaseModel):
    group: str
    project: Optional[str] = None
    group_id: Optional[int] = None
    description: Optional[str] = None
    modified_by: Optional[str] = None
    modified_on: Optional[str] = None
    library_url: Optional[str] = None  # the group in Azure DevOps
    releases: list[str] = Field(default_factory=list)  # rows, in the settings' order
    labels: list[str] = Field(default_factory=list)  # columns, in the settings' order
    variables: list[ReleaseVariable] = Field(default_factory=list)
    fetched_at: Optional[str] = None
    error: Optional[str] = None
    error_kind: Optional[ErrorKind] = None


def fetch_group(org_url: str, project: str, token: str, group: str, timeout: float = TIMEOUT) -> dict:
    """The variable group as Azure DevOps returns it (distributedtask/variablegroups, looked up by name)."""
    query = urllib.parse.urlencode({"groupName": group, "api-version": "7.1"})
    url = f"{org_url.rstrip('/')}/{urllib.parse.quote(project)}/_apis/distributedtask/variablegroups?{query}"
    auth = base64.b64encode(f":{token}".encode()).decode()
    request = urllib.request.Request(url, headers={"Authorization": f"Basic {auth}", "Accept": "application/json",
                                                   "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as response:
            body = response.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise ReleaseVarsError("rejected", "Azure DevOps refused the access token (401): it is wrong or has expired. "
                                               "Save a new one under Connections on the Home page.") from e
        if e.code == 403:
            raise ReleaseVarsError("forbidden", "The Azure DevOps access token may not read the Library (403). Give it the "
                                                "Variable Groups (Read) scope, or create a token with it.") from e
        if e.code == 404:
            raise ReleaseVarsError("not_found", f"Azure DevOps has no project {project!r} (404).") from e
        raise ReleaseVarsError("unreachable", f"Azure DevOps answered HTTP {e.code}.") from e
    except (urllib.error.URLError, OSError) as e:
        raise ReleaseVarsError("unreachable", f"Cannot reach Azure DevOps: {getattr(e, 'reason', e)}") from e
    try:
        data = json.loads(body)
    except ValueError as e:
        # a token Azure DevOps does not accept gets its sign-in page (HTTP 203), not a 401
        raise ReleaseVarsError("rejected", "Azure DevOps answered with its sign-in page: the access token is wrong or has "
                                           "expired. Save a new one under Connections on the Home page.") from e
    groups = [g for g in data.get("value") or [] if str(g.get("name", "")).lower() == group.lower()]
    if not groups:
        raise ReleaseVarsError("not_found", f"No variable group named {group!r} in the Library of {project}, or the token "
                                            "may not see it.")
    return groups[0]


def shape(raw: dict, wanted: dict[str, dict[str, str]], group: str, org_url: Optional[str] = None,
          project: Optional[str] = None) -> ReleaseVariables:
    """The wanted variables (release -> display name -> variable name) with their values from the group.
    Variable names are matched without regard to case, as Azure DevOps does."""
    found = {str(k).lower(): v or {} for k, v in (raw.get("variables") or {}).items()}
    variables, labels = [], []
    for release, fields in wanted.items():
        for label, name in fields.items():
            if label not in labels:
                labels.append(label)
            v = found.get(name.lower())
            variables.append(ReleaseVariable(
                release=release, label=label, name=name, found=v is not None, secret=bool(v and v.get("isSecret")),
                value=None if v is None or v.get("isSecret") else (None if v.get("value") is None else str(v.get("value"))),
            ))
    gid = raw.get("id")
    link = None
    if org_url and project and gid is not None:
        link = (f"{org_url.rstrip('/')}/{urllib.parse.quote(project)}/_library?itemType=VariableGroups"
                f"&view=VariableGroupView&variableGroupId={gid}")
    by = raw.get("modifiedBy") or {}
    return ReleaseVariables(
        group=raw.get("name") or group, project=project, group_id=gid, description=raw.get("description") or None,
        modified_by=by.get("displayName") or by.get("uniqueName"), modified_on=raw.get("modifiedOn"),
        library_url=link, releases=list(wanted), labels=labels, variables=variables,
        fetched_at=datetime.now(timezone.utc).isoformat(),
    )


def failed(group: str, wanted: dict[str, dict[str, str]], error: ReleaseVarsError, project: Optional[str] = None) -> ReleaseVariables:
    """What the page shows when the group cannot be read: the variables it looks for, and why."""
    out = shape({}, wanted, group, project=project)
    out.error, out.error_kind = str(error), error.kind
    return out
