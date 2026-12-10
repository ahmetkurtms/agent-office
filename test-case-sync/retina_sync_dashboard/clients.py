"""Minimal HTTP clients for Azure DevOps and RETINA (Codebeamer REST v3).

Standard library only so the dashboard runs without extra packages.
"""

from __future__ import annotations

import base64
import json
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from .sync_core import normalize_retina_result, retina_step_texts, step_signature

RESULT_FIELD_NAMES = ("result", "test run result", "testrunresult", "run result")
TRANSIENT_STATUSES = (429, 500, 502, 503, 504)
# RETINA sits behind Cloudflare, which rejects the default "Python-urllib" signature (error 1010).
USER_AGENT = "nxa-retina-sync-dashboard/1.0"


class ClientError(Exception):
	def __init__(self, message: str, status: Optional[int] = None):
		super().__init__(message)
		self.status = status


def _basic(user: str, secret: str) -> str:
	return "Basic " + base64.b64encode(f"{user}:{secret}".encode("utf-8")).decode("ascii")


def _ssl_context(ca_bundle: Optional[str]) -> ssl.SSLContext:
	return ssl.create_default_context(cafile=ca_bundle) if ca_bundle else ssl.create_default_context()


def _get(url: str, headers: dict[str, str], context: ssl.SSLContext, timeout: int = 120, attempts: int = 4) -> bytes:
	"""GET with retries for transient failures (connection resets, timeouts, 429/5xx)."""
	request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers})
	for attempt in range(1, attempts + 1):
		try:
			with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
				return response.read()
		except urllib.error.HTTPError as exc:
			body = exc.read()[:300].decode("utf-8", "replace")
			if exc.code in TRANSIENT_STATUSES and attempt < attempts:
				time.sleep(2 ** attempt)
				continue
			raise ClientError(f"HTTP {exc.code} for {url}: {body}", exc.code) from exc
		except (urllib.error.URLError, OSError) as exc:
			reason = getattr(exc, "reason", exc)
			if attempt < attempts and not isinstance(reason, socket.gaierror):
				time.sleep(2 ** attempt)
				continue
			raise ClientError(f"Connection failed for {url}: {reason}") from exc
	raise ClientError(f"Request failed for {url}")


class AzureDevOpsClient:
	def __init__(self, org_url: str, project: str, pat: str, ca_bundle: Optional[str] = None):
		self.base = f"{org_url.rstrip('/')}/{urllib.parse.quote(project)}/_apis"
		self.headers = {"Authorization": _basic("", pat), "Accept": "application/json"}
		self.context = _ssl_context(ca_bundle)

	def _json(self, path: str, _timeout: int = 120, _attempts: int = 4, **params: Any) -> Any:
		params.setdefault("api-version", "7.1")
		url = f"{self.base}/{path}?{urllib.parse.urlencode(params)}"
		try:
			body = _get(url, self.headers, self.context, timeout=_timeout, attempts=_attempts)
		except ClientError as exc:
			if exc.status == 401:
				raise ClientError("Azure DevOps rejected the PAT (401): it is invalid or expired. Create a new one and re-enter it in Credentials.", 401) from exc
			if exc.status == 403:
				raise ClientError(f"Azure DevOps PAT lacks permission for this call (403). Required scopes: Build (Read), Code (Read), Test Management (Read). [{path}]", 403) from exc
			raise
		try:
			return json.loads(body) if body.strip() else {}
		except ValueError as exc:
			# An invalid/expired PAT gets HTTP 203 with the HTML sign-in page instead of a 401.
			raise ClientError("Azure DevOps returned a sign-in page instead of data: the PAT is invalid or expired. Re-enter it in Credentials.", 401) from exc

	def verify(self, timeout: int = 120, attempts: int = 4) -> str:
		self._json("build/definitions", _timeout=timeout, _attempts=attempts, **{"$top": 1})
		return "ok"

	def list_definitions(self, name_filter: str = "") -> list[dict[str, Any]]:
		params = {"name": f"*{name_filter}*"} if name_filter else {}
		data = self._json("build/definitions", **params)
		return sorted(({"id": d["id"], "name": d["name"], "path": d.get("path")} for d in data.get("value", [])), key=lambda d: d["name"])

	def list_builds(self, definition_id: int, top: int) -> list[dict[str, Any]]:
		data = self._json("build/builds", definitions=definition_id, **{"$top": top, "queryOrder": "queueTimeDescending"})
		return [
			{
				"id": b["id"],
				"buildNumber": b.get("buildNumber"),
				"status": b.get("status"),
				"result": b.get("result"),
				"reason": b.get("reason"),
				"branch": b.get("sourceBranch"),
				"queueTime": b.get("queueTime"),
				"finishTime": b.get("finishTime"),
				"requestedFor": (b.get("requestedFor") or {}).get("displayName"),
				"url": (b.get("_links") or {}).get("web", {}).get("href"),
				"templateParameters": b.get("templateParameters") or {},
			}
			for b in data.get("value", [])
		]

	def build(self, build_id: int) -> dict[str, Any]:
		return self._json(f"build/builds/{build_id}")

	def pipeline_run(self, pipeline_id: int, run_id: int) -> dict[str, Any]:
		return self._json(f"pipelines/{pipeline_id}/runs/{run_id}")

	def test_runs(self, build_id: int) -> list[dict[str, Any]]:
		"""Test runs published to the Azure DevOps 'Tests' tab for a build."""
		build_uri = f"vstfs:///Build/Build/{build_id}"
		return self._json("test/runs", buildUri=build_uri, includeRunDetails="true", **{"$top": 1000}).get("value", [])

	def repository(self, name_or_id: str) -> dict[str, Any]:
		return self._json(f"git/repositories/{urllib.parse.quote(name_or_id)}")

	def commits(self, repo: str, item_path: str, branch: str, from_date: str) -> list[dict[str, Any]]:
		"""Commits on `branch` touching `item_path` since `from_date` (ISO)."""
		data = self._json(f"git/repositories/{urllib.parse.quote(repo)}/commits", **{
			"searchCriteria.itemPath": item_path,
			"searchCriteria.itemVersion.version": branch,
			"searchCriteria.fromDate": from_date,
			"$top": 20,
		})
		return [{"id": c.get("commitId", "")[:9], "date": (c.get("committer") or {}).get("date"),
				 "author": (c.get("author") or {}).get("name"), "message": (c.get("comment") or "").splitlines()[0] if c.get("comment") else ""}
				for c in data.get("value", [])]

	def git_zip(self, repo: str, path: str, version: str, version_type: str = "branch") -> bytes:
		params = {
			"scopePath": path,
			"recursionLevel": "Full",
			"versionDescriptor.version": version,
			"versionDescriptor.versionType": version_type,
			"$format": "zip",
			"download": "true",
			"api-version": "7.1",
		}
		url = f"{self.base}/git/repositories/{urllib.parse.quote(repo)}/items?{urllib.parse.urlencode(params)}"
		return _get(url, {**self.headers, "Accept": "application/zip"}, self.context, timeout=600)

	def timeline(self, build_id: int) -> list[dict[str, Any]]:
		return self._json(f"build/builds/{build_id}/timeline").get("records", []) or []

	def log_text(self, build_id: int, log_id: int) -> str:
		url = f"{self.base}/build/builds/{build_id}/logs/{log_id}?api-version=7.1"
		return _get(url, {**self.headers, "Accept": "text/plain"}, self.context).decode("utf-8", "replace")

	def artifact_zip(self, build_id: int, artifact_name: str) -> Optional[bytes]:
		try:
			data = self._json(f"build/builds/{build_id}/artifacts", artifactName=artifact_name)
		except ClientError as exc:
			if exc.status == 404:
				return None
			raise
		url = (data.get("resource") or {}).get("downloadUrl")
		if not url:
			return None
		return _get(url, {**self.headers, "Accept": "application/zip"}, self.context, timeout=600)


class RetinaClient:
	def __init__(self, api_base: str, auth_header: str, ca_bundle: Optional[str] = None, workers: int = 8, cf_access_token: str = ""):
		self.api_base = api_base.rstrip("/")
		self.headers = {"Authorization": auth_header, "Accept": "application/json"}
		if cf_access_token:
			# RETINA is protected by Cloudflare Access; the user's CF_Authorization cookie value is accepted in this header.
			self.headers["cf-access-token"] = cf_access_token
		self.context = _ssl_context(ca_bundle)
		self.workers = workers

	@staticmethod
	def auth_from(user: str, password: str, token: str) -> Optional[str]:
		if user and password:
			return _basic(user, password)
		if token:
			return f"Basic {token}"
		return None

	def _json(self, path: str, _timeout: int = 120, _attempts: int = 4, **params: Any) -> Any:
		query = f"?{urllib.parse.urlencode(params)}" if params else ""
		url = f"{self.api_base}/{path}{query}"
		try:
			body = _get(url, self.headers, self.context, timeout=_timeout, attempts=_attempts)
		except ClientError as exc:
			if exc.status in (401, 403):
				raise ClientError(f"RETINA rejected the credentials (HTTP {exc.status}): check username/password or CB_AUTH_TOKEN, and that your account can read this tracker.", exc.status) from exc
			raise
		try:
			return json.loads(body)
		except ValueError as exc:
			snippet = body[:120].decode("utf-8", "replace").replace("\n", " ")
			if b"Cloudflare Access" in body:
				raise ClientError("RETINA is behind Cloudflare Access: set the CF_Authorization token in Credentials (missing or expired).") from exc
			raise ClientError(f"Non-JSON response from {url} (likely SSO login page or wrong API base): {snippet}") from exc

	def verify(self, timeout: int = 120, attempts: int = 4) -> str:
		self._json("projects", _timeout=timeout, _attempts=attempts)
		return "ok"

	def item(self, item_id: int) -> dict[str, Any]:
		return self._json(f"items/{item_id}")

	def children(self, item_id: int) -> list[int]:
		ids: list[int] = []
		page = 1
		while True:
			data = self._json(f"items/{item_id}/children", page=page, pageSize=500)
			refs = data.get("itemRefs") or data.get("items") or []
			ids.extend(int(r["id"]) for r in refs)
			total = data.get("total")
			if not refs or total is None or len(ids) >= int(total):
				return ids
			page += 1

	def test_run_tree(self, root_id: int, max_depth: int = 4, on_progress: Optional[Callable[[int, int], None]] = None) -> dict[str, Any]:
		"""Collect leaf test runs under a root test run with their results.

		on_progress(read, known): called while the test runs are read, one request each; known grows as the tree is
		walked. It may raise to stop the walk (a cancelled scan)."""
		root = self.item(root_id)
		leaves: list[dict[str, Any]] = []
		frontier = [(root_id, 0)]
		known = 0
		with ThreadPoolExecutor(max_workers=self.workers) as pool:
			while frontier:
				child_lists = list(pool.map(lambda node: (node, self.children(node[0])), frontier))
				next_frontier: list[tuple[int, int]] = []
				leaf_ids: list[int] = []
				for (item_id, depth), kids in child_lists:
					if kids and depth < max_depth:
						next_frontier.extend((kid, depth + 1) for kid in kids)
					elif item_id != root_id:
						leaf_ids.append(item_id)
				known += len(leaf_ids)
				try:
					for leaf in pool.map(lambda i: _summarize_item(self.item(i)), leaf_ids):
						leaves.append(leaf)
						if on_progress and (len(leaves) % 10 == 0 or len(leaves) == known):
							on_progress(len(leaves), known)
				except BaseException:
					pool.shutdown(wait=False, cancel_futures=True)  # stopped: do not wait for the queued requests
					raise
				frontier = next_frontier

		by_status: dict[str, int] = {}
		for leaf in leaves:
			by_status[leaf["status"]] = by_status.get(leaf["status"], 0) + 1
		return {
			"id": root_id,
			"name": root.get("name"),
			"parent": _ref(root.get("parent")),
			"total": len(leaves),
			"byStatus": by_status,
			"rawResults": sorted({leaf["raw"] for leaf in leaves if leaf["raw"]}),
			"tests": leaves,
		}


def _ref(value: Any) -> Optional[dict[str, Any]]:
	if isinstance(value, list):
		value = value[0] if value else None
	return {"id": value.get("id"), "name": value.get("name")} if isinstance(value, dict) and value.get("id") else None


def _summarize_item(item: dict[str, Any]) -> dict[str, Any]:
	raw = _result_value(item)
	return {"id": item.get("id"), "name": item.get("name") or "", "raw": raw, "status": normalize_retina_result(raw), "testCase": _test_case_refs(item),
			"stepSig": step_signature(retina_step_texts(item))}


def _test_case_refs(item: dict[str, Any]) -> list[dict[str, Any]]:
	"""Test case(s) a RETINA test run points to (field names vary per tracker configuration)."""
	def refs(value: Any) -> list[dict[str, Any]]:
		values = value if isinstance(value, list) else [value]
		return [{"id": v.get("id"), "name": v.get("name")} for v in values if isinstance(v, dict) and v.get("id")]

	found: list[dict[str, Any]] = []
	for key, value in item.items():
		if "testcase" in key.lower():
			found += refs(value)
	for field in item.get("customFields") or []:
		if "testcase" in str(field.get("name", "")).replace(" ", "").lower():
			found += refs(field.get("values") or field.get("value"))
	return found[:5]


def _result_value(item: dict[str, Any]) -> Optional[str]:
	# RETINA stores the test run conclusion (Passed/Failed/Blocked...) in "resolutions".
	resolution = item.get("resolutions")
	if isinstance(resolution, list) and resolution:
		resolution = resolution[0]
	if isinstance(resolution, dict) and resolution.get("name"):
		return resolution["name"]
	for field in item.get("customFields") or []:
		if str(field.get("name", "")).strip().lower() in RESULT_FIELD_NAMES:
			values = field.get("values")
			if isinstance(values, list) and values:
				return values[0].get("name")
			value = field.get("value")
			if isinstance(value, str):
				return value
	for key in ("result", "testRunResult"):
		value = item.get(key)
		if isinstance(value, dict):
			return value.get("name")
		if isinstance(value, str):
			return value
	status = item.get("status")
	return status.get("name") if isinstance(status, dict) else None
