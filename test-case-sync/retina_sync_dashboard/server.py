"""Local web dashboard: pipeline Allure results vs RETINA test runs.

Start with run.bat (Windows) / run.sh, or from the folder containing the package:
	python -m retina_sync_dashboard

It can also run inside another local app (UltraCU serves it at /sync/): that app creates Settings(managed=True) and a
SyncService, gives it the connections with SyncService.set_connections() and passes requests to dispatch(). The
credentials panel is then hidden: the host app owns the credentials.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

from . import report_xlsx, sync_core
from .clients import AzureDevOpsClient, ClientError, RetinaClient

HERE = Path(__file__).resolve().parent
STATIC_DIR = HERE / "static"
TOKENS_CSS = HERE.parents[1] / "ui" / "tokens.css"  # the shared UltraCU tokens, when the dashboard runs on its own


def _default_cache_dir() -> Path:
	base = os.getenv("LOCALAPPDATA") or os.getenv("XDG_CACHE_HOME") or str(Path.home() / ".cache")
	return Path(base) / "RetinaSyncDashboard" / "cache"


CACHE_DIR = Path(os.getenv("DASHBOARD_CACHE_DIR") or _default_cache_dir())
CACHE_VERSION = 4


class Settings:
	def __init__(self, managed: bool = False) -> None:
		# managed: another app (UltraCU's Home page) owns the credentials; this dashboard neither asks for nor takes them
		self.managed = managed
		self.azdo_org = os.getenv("AZDO_ORG_URL", "https://dev.azure.com/diaitads")
		self.azdo_project = os.getenv("AZDO_PROJECT", "Nexus-Automation")
		self.azdo_pat = os.getenv("AZDO_PAT", "")
		self.retina_api = os.getenv("RETINA_API_BASE", "https://retina.roche.com/cb/api/v3")
		self.retina_web = os.getenv("RETINA_WEB_BASE", "https://retina.roche.com/cb")
		self.retina_auth = RetinaClient.auth_from(
			os.getenv("RETINA_USERNAME", ""), os.getenv("RETINA_PASSWORD", ""), os.getenv("CB_AUTH_TOKEN", "")
		)
		self.ca_bundle = os.getenv("RETINA_CA_BUNDLE") or None
		self.cf_access_token = os.getenv("RETINA_CF_ACCESS_TOKEN", "")
		self.default_filter = os.getenv("DASHBOARD_PIPELINE_FILTER", "e2e")
		self.code_repo = os.getenv("CODEBASE_REPO", "nxa-test-automation")
		self.code_branch = os.getenv("CODEBASE_BRANCH", "main")
		self.code_path = os.getenv("CODEBASE_PATH", "/test/E2E")

	def public(self) -> dict[str, Any]:
		return {
			"azdoOrg": self.azdo_org,
			"azdoProject": self.azdo_project,
			"azdoConfigured": bool(self.azdo_pat),
			"retinaApi": self.retina_api,
			"retinaWeb": self.retina_web,
			"retinaConfigured": bool(self.retina_auth),
			"defaultFilter": self.default_filter,
			"managed": self.managed,
			"codebase": f"{self.code_repo}@{self.code_branch}{self.code_path}",
		}


# what an analysis is doing now: (step in words, how far 0..1); it raises Cancelled when the scan was cancelled
Progress = Callable[[str, float], None]


def _no_progress(text: str, fraction: float) -> None:
	return None


class Cancelled(BaseException):
	"""The scan was cancelled. A BaseException, so that the analysis' own `except Exception` blocks let it through."""


class ScanJob:
	"""One scan running in the background: the runs it covers, what each run in progress is doing, the runs done."""

	KEEP = 4  # finished scans kept for their results

	def __init__(self, definition_id: int, top: int, refresh: bool) -> None:
		self.id = uuid.uuid4().hex[:12]
		self.definition_id, self.top, self.refresh = definition_id, top, refresh
		self.state = "running"  # running, done, cancelled, failed
		self.message = "Listing the pipeline runs…"
		self.error: Optional[str] = None
		self.builds: list[dict[str, Any]] = []
		self.active: dict[int, dict[str, Any]] = {}  # build id -> {buildId, buildNumber, queueTime, step, fraction}
		self.runs: list[dict[str, Any]] = []  # analyzed runs, in the order they finished
		self.result: Optional[dict[str, Any]] = None  # mapping and overall, once done
		self.cancelled = False
		self.started, self.finished = time.time(), None
		self.lock = threading.Lock()

	def step(self, build_id: int, text: str, fraction: float) -> None:
		if self.cancelled:
			raise Cancelled()
		with self.lock:
			entry = self.active.get(build_id)
			if entry is not None:
				entry["step"], entry["fraction"] = text, max(entry["fraction"], min(1.0, fraction))

	def view(self, since: int = 0) -> dict[str, Any]:
		"""The scan for the page: progress, and the runs finished from position `since` on (each is sent once)."""
		with self.lock:
			done, active = len(self.runs), [dict(a) for a in self.active.values()]
			total = len(self.builds)
			fraction = 1.0 if self.state != "running" else ((done + sum(a["fraction"] for a in active)) / total if total else 0.0)
			return {
				"id": self.id, "state": self.state, "message": self.message, "error": self.error,
				"total": total, "done": done, "fraction": round(min(1.0, fraction), 4),
				"elapsed": round((self.finished or time.time()) - self.started, 1),
				"active": sorted(active, key=lambda a: a.get("queueTime") or "", reverse=True),
				"runs": self.runs[since:], "next": done, "result": self.result,
			}


def _error_report(build_id: int, exc: BaseException) -> dict[str, Any]:
	return {"buildId": build_id, "error": str(exc), "categories": [], "formal": None,
			"summary": {"status": "ISSUES", "verdicts": {}, "categories": 0, "expectedTotal": 0, "retinaTotal": 0}}


class SyncService:
	def __init__(self, settings: Settings):
		self.settings = settings
		self._locks: dict[int, threading.Lock] = {}
		self._locks_guard = threading.Lock()
		self._codebase: Optional[tuple[float, list[dict[str, Any]]]] = None
		self._codebase_error: Optional[str] = None
		self._codebase_lock = threading.Lock()
		self._jobs: dict[str, ScanJob] = {}
		self._jobs_lock = threading.Lock()
		self.configure()

	def configure(self, azdo_pat: str = "", retina_user: str = "", retina_password: str = "", retina_token: str = "", retina_api: str = "", cf_access_token: str = "") -> None:
		"""(Re)build clients; values are kept in memory only."""
		settings = self.settings
		if cf_access_token:
			settings.cf_access_token = cf_access_token
		if azdo_pat:
			settings.azdo_pat = azdo_pat
		if retina_api:
			settings.retina_api = retina_api.rstrip("/")
			settings.retina_web = re.sub(r"/(api|rest)/v3$", "", settings.retina_api)
		auth = RetinaClient.auth_from(retina_user, retina_password, retina_token)
		if auth:
			settings.retina_auth = auth
		self._build_clients()

	def set_connections(self, *, azdo_org: str, azdo_project: str, azdo_pat: str, retina_api: str,
						retina_auth: Optional[str], cf_access_token: str, code_repo: str, code_branch: str,
						code_path: str) -> None:
		"""Replace every connection setting at once (a host app's saved credentials; empty values clear)."""
		settings = self.settings
		codebase_changed = (settings.azdo_org, settings.azdo_project, settings.azdo_pat, settings.code_repo,
							settings.code_branch, settings.code_path) != (azdo_org.rstrip("/"), azdo_project, azdo_pat,
																	  code_repo, code_branch, code_path)
		settings.azdo_org, settings.azdo_project, settings.azdo_pat = azdo_org.rstrip("/"), azdo_project, azdo_pat
		settings.retina_api = retina_api.rstrip("/")
		settings.retina_web = re.sub(r"/(api|rest)/v3$", "", settings.retina_api)
		settings.retina_auth = retina_auth
		settings.cf_access_token = cf_access_token
		settings.code_repo, settings.code_branch, settings.code_path = code_repo, code_branch, code_path
		if codebase_changed:
			with self._codebase_lock:
				self._codebase, self._codebase_error = None, None
		self._build_clients()

	def clear_credentials(self) -> None:
		"""Forget every secret held in memory (env-provided ones included)."""
		settings = self.settings
		settings.azdo_pat = ""
		settings.retina_auth = None
		settings.cf_access_token = ""
		self._build_clients()

	def verify_credentials(self) -> dict[str, Any]:
		def check(client: Any) -> dict[str, Any]:
			if client is None:
				return {"ok": False, "message": "not set"}
			try:
				client.verify()
				return {"ok": True, "message": "ok"}
			except ClientError as exc:
				return {"ok": False, "message": str(exc)}
		return {"azdo": check(self.azdo), "retina": check(self.retina)}

	def _build_clients(self) -> None:
		settings = self.settings
		self.azdo = AzureDevOpsClient(settings.azdo_org, settings.azdo_project, settings.azdo_pat) if settings.azdo_pat else None
		self.retina = RetinaClient(settings.retina_api, settings.retina_auth, settings.ca_bundle, cf_access_token=settings.cf_access_token) if settings.retina_auth else None

	def scan(self, definition_id: int, top: int, refresh: bool) -> dict[str, Any]:
		"""Analyze the latest runs and map every RETINA root test run to its pipeline run (in one request; the page
		uses start_scan instead, which shows its progress)."""
		builds = self._require_azdo().list_builds(definition_id, top)
		if refresh and builds:
			self.codebase_cases(refresh=True)  # once for the scan, not once per run

		def one(build: dict[str, Any]) -> dict[str, Any]:
			try:
				return {**build, "report": self.analyze(build["id"], refresh=refresh, refresh_codebase=False)}
			except Exception as exc:  # noqa: BLE001 - shown per run in the UI
				return {**build, "report": _error_report(build["id"], exc)}

		with ThreadPoolExecutor(max_workers=3) as pool:
			runs = list(pool.map(one, builds))
		return {"runs": runs, **self._scan_summary(runs)}

	def _scan_summary(self, runs: list[dict[str, Any]]) -> dict[str, Any]:
		"""Every RETINA root test run with its pipeline run (newest run first), and the totals of each category's latest run."""
		runs = sorted(runs, key=lambda r: r.get("queueTime") or "", reverse=True)  # a background scan finishes them in any order
		mapping = [
			{
				"retinaRunId": c["retina"]["rootTestRunItemId"],
				"retinaRunName": c["retina"]["name"],
				"retinaUrl": c["retina"].get("url"),
				"buildId": run["id"],
				"buildNumber": run["buildNumber"],
				"buildUrl": run["url"],
				"queueTime": run["queueTime"],
				"formal": c["formal"],
				"category": c["category"],
				"expected": c["pipeline"]["expected"],
				"retinaTotal": c["retina"]["total"],
				"delta": c["delta"],
				"verdict": c["verdict"],
			}
			for run in runs
			for c in run["report"].get("categories", [])
			if c["retina"]["rootTestRunItemId"] is not None
		]
		latest: dict[str, dict[str, Any]] = {}
		for run in sorted(runs, key=lambda r: r.get("queueTime") or ""):
			for c in run["report"].get("categories", []):
				if c["retina"]["rootTestRunItemId"] is not None:
					latest[c["category"]] = c
		cases = self.codebase_cases()
		overall = {
			"codebase": sum(1 for c in cases if not c["ignored"]) if cases is not None else None,
			"pipeline": sum(c["pipeline"].get("unique") or 0 for c in latest.values()),
			"retina": sum(c["retina"].get("total") or 0 for c in latest.values()),
			"categories": len(latest),
		}
		return {"mapping": mapping, "overall": overall}

	# ---- the scan in the background, with its progress

	def start_scan(self, definition_id: int, top: int, refresh: bool) -> ScanJob:
		"""Starts a scan in the background (a scan still running is cancelled: one at a time) and returns it."""
		self._require_azdo()  # a missing PAT is answered at once, not inside the job
		job = ScanJob(definition_id, top, refresh)
		with self._jobs_lock:
			for old in self._jobs.values():
				old.cancelled = True
			self._jobs[job.id] = job
			for old_id in list(self._jobs)[:-ScanJob.KEEP]:
				del self._jobs[old_id]
		threading.Thread(target=self._run_scan, args=(job,), name=f"scan-{job.id}", daemon=True).start()
		return job

	def job(self, job_id: str) -> Optional[ScanJob]:
		with self._jobs_lock:
			return self._jobs.get(job_id)

	def _run_scan(self, job: ScanJob) -> None:
		try:
			builds = self._require_azdo().list_builds(job.definition_id, job.top)
			with job.lock:
				job.builds = builds
				job.message = f"Analyzing {len(builds)} run{'s' if len(builds) != 1 else ''}…" if builds else "No runs found for this pipeline."
			if job.refresh and builds:
				with job.lock:
					job.message = "Reading the codebase (once per scan)…"
				self.codebase_cases(refresh=True)

			def one(build: dict[str, Any]) -> None:
				if job.cancelled:
					return
				with job.lock:
					job.active[build["id"]] = {"buildId": build["id"], "buildNumber": build.get("buildNumber"),
											   "queueTime": build.get("queueTime"), "step": "Starting…", "fraction": 0.0}
				run: Optional[dict[str, Any]]
				try:
					report = self.analyze(build["id"], refresh=job.refresh, refresh_codebase=False,
										  progress=lambda text, fraction: job.step(build["id"], text, fraction))
					run = {**build, "report": report}
				except Cancelled:
					run = None
				except Exception as exc:  # noqa: BLE001 - shown per run in the UI
					run = {**build, "report": _error_report(build["id"], exc)}
				with job.lock:
					job.active.pop(build["id"], None)
					if run is not None:
						job.runs.append(run)

			with ThreadPoolExecutor(max_workers=3) as pool:
				list(pool.map(one, builds))
			summary = self._scan_summary(job.runs)
			with job.lock:
				job.result = summary
				job.state = "cancelled" if job.cancelled else "done"
				job.message = (f"Cancelled after {len(job.runs)} of {len(job.builds)} runs." if job.cancelled
							   else f"Analyzed {len(job.runs)} run{'s' if len(job.runs) != 1 else ''}.")
		except Exception as exc:  # noqa: BLE001 - shown to the user
			with job.lock:
				job.state, job.error, job.message = "failed", str(exc), "The scan stopped."
		finally:
			job.finished = time.time()

	def _require_azdo(self) -> AzureDevOpsClient:
		if not self.azdo:
			raise ClientError("Azure DevOps PAT is not set. Enter it in the Credentials panel.")
		return self.azdo

	def definitions(self, name_filter: str) -> list[dict[str, Any]]:
		return self._require_azdo().list_definitions(name_filter)

	def runs(self, definition_id: int, top: int) -> list[dict[str, Any]]:
		builds = self._require_azdo().list_builds(definition_id, top)
		for build in builds:
			cached = self._read_cache(build["id"])
			build["cachedReport"] = cached["summary"] if cached else None
			build["cachedFormal"] = cached.get("formal") if cached else None
		return builds

	def analyze(self, build_id: int, refresh: bool = False, progress: Progress = _no_progress,
				refresh_codebase: Optional[bool] = None) -> dict[str, Any]:
		"""refresh_codebase: read the codebase again (default: when refresh); a scan reads it once for all its runs."""
		report = self._analyze_cached(build_id, refresh, progress)
		progress("Comparing with the codebase" + ("" if self._codebase else " (read once, takes a while)"), .9)
		cases = self.codebase_cases(refresh if refresh_codebase is None else refresh_codebase)
		s = self.settings
		source = f"{s.code_repo}@{s.code_branch}{s.code_path}"
		for c in report.get("categories", []):
			sync_core.attach_codebase(c, sync_core.codebase_cases_for(cases, c["category"]) if cases is not None else None, source)
		report["codebaseError"] = self._codebase_error
		self._explain_not_run(build_id, report)
		cats = report.get("categories", [])
		report["sources"] = {
			"codebase": sum((c.get("codebase") or {}).get("total", 0) for c in cats) if cases is not None else None,
			"pipeline": sum(c["pipeline"].get("unique") or 0 for c in cats),
			"retina": sum(c["retina"].get("total") or 0 for c in cats),
		}
		report.setdefault("summary", {})["sources"] = report["sources"]
		return report

	def _explain_not_run(self, build_id: int, report: dict[str, Any]) -> None:
		rows = [t for c in report.get("categories", []) for t in c.get("tests") or [] if t["state"] == "NOT_IN_PIPELINE"]
		if not rows:
			return
		azdo = self._require_azdo()
		try:
			queue_time = report.get("queueTime") or azdo.build(build_id).get("queueTime")
		except ClientError:
			return
		report["queueTime"] = queue_time
		s = self.settings
		history: dict[str, list[dict[str, Any]]] = {}
		for row in rows:
			path = ((row.get("codebase") or {}).get("file") or "").rsplit(":", 1)[0]
			if path and path not in history:
				full = f"{s.code_path.rstrip('/')}/{path.split('/', 1)[1] if path.startswith('E2E/') else path}"
				try:
					history[path] = azdo.commits(s.code_repo, full, s.code_branch, queue_time[:10])
				except ClientError:
					history[path] = []
			sync_core.explain_not_run(row, queue_time, history.get(path, []))

	def codebase_cases(self, refresh: bool = False) -> Optional[list[dict[str, Any]]]:
		with self._codebase_lock:
			if self._codebase and not refresh and time.time() - self._codebase[0] < 600:
				return self._codebase[1]
			s = self.settings
			try:
				cases = sync_core.parse_feature_zip(self._require_azdo().git_zip(s.code_repo, s.code_path, s.code_branch))
				self._codebase, self._codebase_error = (time.time(), cases), None
			except Exception as exc:  # noqa: BLE001 - shown to the user
				self._codebase_error = f"Codebase read failed ({s.code_repo}@{s.code_branch}): {exc}"
			return self._codebase[1] if self._codebase else None

	def _analyze_cached(self, build_id: int, refresh: bool, progress: Progress = _no_progress) -> dict[str, Any]:
		with self._lock_for(build_id):
			if not refresh:
				cached = self._read_cache(build_id)
				if cached:
					progress("Analyzed before: from the cache", .85)
					return cached
			report = self._analyze(build_id, progress)
			if report["cacheable"]:
				self._write_cache(build_id, report)
			return report

	def _analyze(self, build_id: int, progress: Progress = _no_progress) -> dict[str, Any]:
		azdo = self._require_azdo()
		progress("Reading the run's timeline", .03)
		records = azdo.timeline(build_id)
		per_category = sync_core.parse_timeline(records)
		# the categories are analyzed side by side: the run is as far as their average
		shares: dict[str, float] = {}
		shares_lock = threading.Lock()

		def category_progress(category: str) -> Callable[[float, str], None]:
			def report(fraction: float, text: str) -> None:
				with shares_lock:
					shares[category] = max(shares.get(category, 0.0), fraction)
					mean = sum(shares.values()) / max(1, len(per_category))
				progress(f"{category}: {text}", .08 + .77 * mean)
			return report
		import_running = any(
			r.get("type") == "Task" and r.get("state") != "completed" and str(r.get("name", "")).endswith(sync_core.UPLOAD_SUFFIX)
			for r in records
		)

		def one(item: tuple[str, dict[str, Any]]) -> dict[str, Any]:
			category, cat_records = item
			return self._analyze_category(build_id, category, cat_records, category_progress(category))

		with ThreadPoolExecutor(max_workers=4) as pool:
			categories = list(pool.map(one, sorted(per_category.items())))

		formal_flags = {c["formal"] for c in categories}
		formal = None if not categories else (formal_flags.pop() if len(formal_flags) == 1 else "mixed")
		retina_errors = any(c["verdict"] == sync_core.VERDICT_RETINA_ERROR for c in categories)
		ado_tests = None
		progress("Reading the Azure DevOps Tests tab", .86)
		try:
			runs = azdo.test_runs(build_id)
			ado_tests = {
				"runs": len(runs),
				"total": sum(r.get("totalTests") or 0 for r in runs),
				"passed": sum(r.get("passedTests") or 0 for r in runs),
				"byRun": sorted(({"name": r.get("name"), "total": r.get("totalTests") or 0} for r in runs), key=lambda x: x["name"] or ""),
			}
		except Exception as exc:  # noqa: BLE001 - informational only
			ado_tests = {"error": str(exc)}
		parents = {}
		for c in categories:
			p = (c.get("retina") or {}).get("parent")
			if p:
				parents[p["id"]] = {**p, "url": f"{self.settings.retina_web.rstrip('/')}/issue/{p['id']}"}
		return {
			"buildId": build_id,
			"formal": formal,
			"categories": categories,
			"summary": sync_core.summarize_run(categories),
			"adoTests": ado_tests,
			"retinaParents": list(parents.values()),
			"importStagePresent": bool(per_category),
			"cacheable": bool(per_category) and not import_running and not retina_errors,
			"cacheVersion": CACHE_VERSION,
		}

	def _analyze_category(self, build_id: int, category: str, records: dict[str, Any],
						  progress: Callable[[float, str], None] = lambda fraction, text: None) -> dict[str, Any]:
		azdo = self._require_azdo()
		upload_log = cleanup_log = None
		progress(.05, "reading the upload log")
		if (records.get("upload") or {}).get("logId"):
			upload_log = sync_core.parse_upload_log(azdo.log_text(build_id, records["upload"]["logId"]))
		cleanup_record = records.get("cleanup") or {}
		if cleanup_record.get("logId") and cleanup_record.get("result") not in ("", "skipped"):
			cleanup_log = sync_core.parse_cleanup_log(azdo.log_text(build_id, cleanup_record["logId"]))
		formal = sync_core.is_formal(records, upload_log)

		artifact = None
		notes: list[str] = []
		progress(.15, "downloading the Allure results")
		try:
			data = azdo.artifact_zip(build_id, f"Allure_{category}")
			if data is not None:
				artifact = sync_core.summarize_allure_zip(data)
		except Exception as exc:  # noqa: BLE001 - shown to the user
			notes.append(f"Artifact download failed: {exc}")

		retina = None
		retina_error = None
		root_id = upload_log.get("rootTestRunItemId") if upload_log else None
		if root_id is not None:
			if not self.retina:
				retina_error = "RETINA credentials not set (RETINA_USERNAME/RETINA_PASSWORD or CB_AUTH_TOKEN)."
			else:
				progress(.35, "reading the RETINA test runs")
				try:
					retina = self.retina.test_run_tree(root_id, on_progress=lambda read, known: progress(
						.35 + .6 * read / max(1, known), f"reading the RETINA test runs ({read} of {known})"))
				except Exception as exc:  # noqa: BLE001 - shown to the user
					retina_error = f"RETINA read failed: {exc}"

		report = sync_core.build_category_report(category, records, formal, artifact, upload_log, cleanup_log, retina, retina_error)
		report["notes"] = notes + report["notes"]
		report["retina"]["url"] = f"{self.settings.retina_web.rstrip('/')}/issue/{root_id}" if root_id else None
		report["retina"]["rawResults"] = retina.get("rawResults") if retina else []
		report["retina"]["parent"] = retina.get("parent") if retina else None
		return report

	def _lock_for(self, build_id: int) -> threading.Lock:
		with self._locks_guard:
			return self._locks.setdefault(build_id, threading.Lock())

	@staticmethod
	def _cache_path(build_id: int) -> Path:
		return CACHE_DIR / f"{build_id}.json"

	def _read_cache(self, build_id: int) -> Optional[dict[str, Any]]:
		path = self._cache_path(build_id)
		if not path.is_file():
			return None
		try:
			data = json.loads(path.read_text(encoding="utf-8"))
		except (OSError, ValueError):
			return None
		return data if data.get("cacheVersion") == CACHE_VERSION else None

	def _write_cache(self, build_id: int, report: dict[str, Any]) -> None:
		CACHE_DIR.mkdir(parents=True, exist_ok=True)
		self._cache_path(build_id).write_text(json.dumps(report), encoding="utf-8")


class Reply:
	"""One HTTP answer, whichever server sends it (this package's http.server, or a host app)."""

	def __init__(self, status: int, body: bytes, content_type: str, headers: Optional[dict[str, str]] = None):
		self.status, self.body, self.content_type, self.headers = int(status), body, content_type, headers or {}


def _reply(payload: Any, status: int = 200) -> Reply:
	return Reply(status, json.dumps(payload).encode("utf-8"), "application/json")


MANAGED_MESSAGE = "Credentials are set on the UltraCU Home page (Connections), not here."


def dispatch(service: SyncService, settings: Settings, method: str, raw_path: str, content_type: str = "", body: bytes = b"") -> Reply:
	"""Answer one request. raw_path is the path and query relative to the dashboard ("/api/config?x=1")."""
	url = urlparse(raw_path)
	if method == "POST":
		return _post(service, settings, url.path, content_type, body)
	if method not in ("GET", "HEAD"):
		return _reply({"error": "Method not allowed"}, HTTPStatus.METHOD_NOT_ALLOWED)
	query = {k: v[0] for k, v in parse_qs(url.query).items()}
	try:
		return _get_route(service, settings, url.path, query)
	except ClientError as exc:
		return _reply({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
	except (KeyError, ValueError) as exc:
		return _reply({"error": f"Bad request: {exc}"}, HTTPStatus.BAD_REQUEST)
	except Exception as exc:  # noqa: BLE001 - surface unexpected errors in the UI
		traceback.print_exc()
		return _reply({"error": f"Unexpected error: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)


def _post(service: SyncService, settings: Settings, path: str, content_type: str, body: bytes) -> Reply:
	if not (content_type or "").startswith("application/json"):
		return _reply({"error": "Content-Type must be application/json"}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
	if path in ("/api/scan", "/api/scan/cancel"):
		return _post_scan(service, path, body)
	if path not in ("/api/credentials", "/api/credentials/clear"):
		return _reply({"error": "Not found"}, HTTPStatus.NOT_FOUND)
	if settings.managed:
		return _reply({"error": MANAGED_MESSAGE}, HTTPStatus.FORBIDDEN)
	if path == "/api/credentials/clear":
		service.clear_credentials()
		return _reply(settings.public())
	try:
		data = json.loads(body or b"{}")
		service.configure(
			data.get("azdoPat", "").strip(),
			data.get("retinaUser", "").strip(),
			data.get("retinaPassword", ""),
			data.get("retinaToken", "").strip(),
			data.get("retinaApi", "").strip(),
			data.get("cfAccessToken", "").strip(),
		)
		return _reply(settings.public())
	except (ValueError, AttributeError) as exc:
		return _reply({"error": f"Bad request: {exc}"}, HTTPStatus.BAD_REQUEST)


def _post_scan(service: SyncService, path: str, body: bytes) -> Reply:
	"""POST /api/scan {definitionId, top, refresh}: starts a scan; POST /api/scan/cancel {job}: stops it."""
	try:
		data = json.loads(body or b"{}")
		if path == "/api/scan":
			job = service.start_scan(int(data["definitionId"]), max(1, min(int(data.get("top", 20)), 100)), bool(data.get("refresh")))
			return _reply(job.view())
		job = service.job(str(data.get("job", "")))
		if job is None:
			return _reply({"error": "This scan is no longer known (the app was restarted?)."}, HTTPStatus.NOT_FOUND)
		job.cancelled = True
		return _reply(job.view(len(job.runs)))
	except ClientError as exc:
		return _reply({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
	except (KeyError, ValueError, TypeError, AttributeError) as exc:
		return _reply({"error": f"Bad request: {exc}"}, HTTPStatus.BAD_REQUEST)


def _get_route(service: SyncService, settings: Settings, path: str, query: dict[str, str]) -> Reply:
	if path in ("/", "/index.html"):
		return Reply(200, (STATIC_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
	if path == "/ui/tokens.css" and TOKENS_CSS.is_file():
		return Reply(200, TOKENS_CSS.read_bytes(), "text/css; charset=utf-8")
	if path == "/api/config":
		return _reply(settings.public())
	if path == "/api/credentials/test":
		return _reply(service.verify_credentials())
	if path == "/api/pipelines":
		return _reply(service.definitions(query.get("filter", "")))
	if path == "/api/runs":
		return _reply(service.runs(int(query["definitionId"]), min(int(query.get("top", 20)), 100)))
	if path == "/api/scan":
		return _reply(service.scan(int(query["definitionId"]), min(int(query.get("top", 20)), 100), query.get("refresh") == "1"))
	if path == "/api/scan/status":
		job = service.job(query.get("job", ""))
		if job is None:
			return _reply({"error": "This scan is no longer known (the app was restarted?)."}, HTTPStatus.NOT_FOUND)
		return _reply(job.view(max(0, int(query.get("from", 0)))))
	if match := re.fullmatch(r"/api/runs/(\d+)/timeline", path):
		pattern = re.compile(query.get("match", "retina|allure|import|gate"), re.I)
		records = service._require_azdo().timeline(int(match.group(1)))
		return _reply([
			{k: r.get(k) for k in ("type", "name", "state", "result", "parentId", "id")}
			for r in records if pattern.search(r.get("name") or "")
		])
	if match := re.fullmatch(r"/api/runs/(\d+)/repos", path):
		azdo = service._require_azdo()
		b = azdo.build(int(match.group(1)))
		run = azdo.pipeline_run(b["definition"]["id"], b["id"])
		return _reply({"sourceVersion": b.get("sourceVersion"), "repository": b.get("repository"),
					   "resources": (run.get("resources") or {}).get("repositories")})
	if match := re.fullmatch(r"/api/retina/item/(\d+)", path):
		if not service.retina:
			raise ClientError("RETINA credentials not set.")
		return _reply(service.retina.item(int(match.group(1))))
	if path == "/api/retina/raw":
		if not service.retina:
			raise ClientError("RETINA credentials not set.")
		return _reply(service.retina._json(query.get("path", "").lstrip("/")))
	if match := re.fullmatch(r"/api/runs/(\d+)/log/(\d+)", path):
		return _reply({"text": service._require_azdo().log_text(int(match.group(1)), int(match.group(2)))})
	if match := re.fullmatch(r"/api/runs/(\d+)/allure/([^/]+)", path):
		import io, zipfile
		data = service._require_azdo().artifact_zip(int(match.group(1)), f"Allure_{match.group(2)}")
		needle = query.get("name", "").lower()
		found = []
		with zipfile.ZipFile(io.BytesIO(data or b"")) as archive:
			for n in archive.namelist():
				if n.endswith("-result.json"):
					r = json.loads(archive.read(n))
					if needle in str(r.get("name", "")).lower():
						found.append({"file": n, **{k: r.get(k) for k in ("name", "fullName", "status", "labels", "links", "parameters", "historyId", "testCaseId")}})
		return _reply(found[: int(query.get("limit", 20))])
	if match := re.fullmatch(r"/api/retina/(\d+)/tree", path):
		if not service.retina:
			raise ClientError("RETINA credentials not set.")
		return _reply(service.retina.test_run_tree(int(match.group(1))))
	if match := re.fullmatch(r"/api/runs/(\d+)/sync", path):
		return _reply(service.analyze(int(match.group(1)), refresh=query.get("refresh") == "1"))
	if match := re.fullmatch(r"/api/runs/(\d+)/report\.xlsx", path):
		build_id = int(match.group(1))
		report = service.analyze(build_id)
		number = service._require_azdo().build(build_id).get("buildNumber") or build_id
		return Reply(200, report_xlsx.render_report(report), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
					 {"Content-Disposition": f'attachment; filename="retina-sync-{number}.xlsx"'})
	return _reply({"error": "Not found"}, HTTPStatus.NOT_FOUND)


def make_handler(service: SyncService, settings: Settings):
	class Handler(BaseHTTPRequestHandler):
		def log_message(self, fmt: str, *args: Any) -> None:
			print(f"[dashboard] {self.address_string()} {fmt % args}")

		def _send(self, reply: Reply) -> None:
			self.send_response(reply.status)
			self.send_header("Content-Type", reply.content_type)
			self.send_header("Content-Length", str(len(reply.body)))
			self.send_header("Cache-Control", "no-store")
			for name, value in reply.headers.items():
				self.send_header(name, value)
			self.end_headers()
			self.wfile.write(reply.body)

		def _local_request(self) -> bool:
			host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
			if host in ("127.0.0.1", "localhost", "::1"):
				return True
			self._send(_reply({"error": "Forbidden: dashboard only accepts requests addressed to localhost."}, HTTPStatus.FORBIDDEN))
			return False

		def do_POST(self) -> None:  # noqa: N802 - http.server API
			if not self._local_request():
				return
			body = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
			self._send(dispatch(service, settings, "POST", self.path, self.headers.get("Content-Type") or "", body))

		def do_GET(self) -> None:  # noqa: N802 - http.server API
			if not self._local_request():
				return
			self._send(dispatch(service, settings, "GET", self.path))

	return Handler


def main() -> int:
	parser = argparse.ArgumentParser(description="Pipeline Allure vs RETINA sync dashboard")
	parser.add_argument("--port", type=int, default=int(os.getenv("DASHBOARD_PORT", "8765")))
	parser.add_argument("--host", default="127.0.0.1")
	parser.add_argument("--open", action="store_true", help="open the dashboard in the default browser")
	args = parser.parse_args()

	settings = Settings()
	service = SyncService(settings)
	handler = make_handler(service, settings)
	try:
		server = ThreadingHTTPServer((args.host, args.port), handler)
	except OSError:
		print(f"Port {args.port} is in use; picking a free port.")
		server = ThreadingHTTPServer((args.host, 0), handler)
	url = f"http://{args.host}:{server.server_address[1]}"
	print(f"Retina Sync Dashboard: {url}")
	print(f"  Cache:        {CACHE_DIR}")
	print(f"  Azure DevOps: {'configured' if settings.azdo_pat else 'MISSING AZDO_PAT'}")
	print(f"  RETINA:       {'configured' if settings.retina_auth else 'MISSING credentials'}")
	print("Press Ctrl+C to stop.")
	if args.open:
		import webbrowser
		threading.Timer(0.5, webbrowser.open, (url,)).start()
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		pass
	finally:
		server.server_close()
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
