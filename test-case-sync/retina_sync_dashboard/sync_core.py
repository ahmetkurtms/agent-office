"""Pure comparison logic between pipeline Allure artifacts and RETINA test runs.

Nothing in this module performs I/O so every rule can be unit tested.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections import Counter
from typing import Any, Iterable, Optional

from .allure_identity import logical_key

UPLOAD_PREFIX = "Upload "
UPLOAD_SUFFIX = " to RETINA API"
CLEANUP_PREFIX = "Formal Cleanup "
DEFAULT_KEEP_STATUSES = frozenset({"passed"})

ROOT_ID_RE = re.compile(r'"rootTestRunItemId"\s*:\s*"?(\d+)')
HTTP_STATUS_RE = re.compile(r"\bStatus:\s*(\d{3})\b")
FORMALITY_RE = re.compile(r'--formality\s+"([^"]*)"')
CLEANUP_INT_RE = re.compile(r'"(kept|total_results)"\s*:\s*(\d+)')
CLEANUP_REMOVED_RE = re.compile(r'"removed_by_status"\s*:\s*(\{[^}]*\})')

ALLURE_STATUSES = ("passed", "failed", "broken", "skipped", "unknown")
RETINA_TO_ALLURE = {
	"passed": "passed",
	"failed": "failed",
	"blocked": "broken",
	"broken": "broken",
	"skipped": "skipped",
	"not applicable": "skipped",
	"not run": "skipped",
}

VERDICT_MATCH = "MATCH"
VERDICT_MISMATCH = "MISMATCH"
VERDICT_NOT_UPLOADED = "NOT_UPLOADED"
VERDICT_UPLOAD_FAILED = "UPLOAD_FAILED"
VERDICT_SKIPPED_NO_PASSED = "SKIPPED_NO_PASSED"
VERDICT_NO_ROOT_ID = "NO_ROOT_ID"
VERDICT_RETINA_ERROR = "RETINA_ERROR"
VERDICT_NO_ARTIFACT = "NO_ARTIFACT"


def _identity(result: dict[str, Any]) -> str:
	try:
		return logical_key(result)
	except (ValueError, KeyError, TypeError):
		return json.dumps(("uuid", result.get("uuid")))


def summarize_allure_zip(data: bytes) -> dict[str, Any]:
	"""Count Allure results inside a pipeline artifact zip.

	Duplicate logical tests (same fullName + parameters) are collapsed to the
	latest attempt, mirroring merge_allure_results.py and the RETINA import.
	"""
	latest: dict[str, dict[str, Any]] = {}
	attempts: Counter = Counter()
	files = 0
	unparseable = 0
	with zipfile.ZipFile(io.BytesIO(data)) as archive:
		for name in archive.namelist():
			if not name.endswith("-result.json"):
				continue
			files += 1
			try:
				result = json.loads(archive.read(name).decode("utf-8"))
			except (ValueError, UnicodeDecodeError):
				unparseable += 1
				continue
			if not isinstance(result, dict):
				unparseable += 1
				continue
			key = _identity(result)
			attempts[key] += 1
			previous = latest.get(key)
			if previous is None or (result.get("stop") or 0) >= (previous.get("stop") or 0):
				latest[key] = result

	by_status = Counter(_normalize_allure_status(r.get("status")) for r in latest.values())
	return {
		"resultFiles": files,
		"unique": len(latest),
		"duplicates": files - unparseable - len(latest),
		"unparseable": unparseable,
		"byStatus": dict(by_status),
		"tests": sorted(
			({"name": r.get("fullName") or r.get("name") or r.get("uuid"), "title": r.get("name") or "", "status": _normalize_allure_status(r.get("status")),
			  "tcid": _internal_tcid(r), "runTcid": _param_tcid(r), "fullName": r.get("fullName"), "attempts": attempts[k],
			  "stepSig": step_signature(_allure_step_names(r))} for k, r in latest.items()),
			key=lambda t: str(t["name"]),
		),
	}


_QUOTED_RE = re.compile(r"'([^']*)'")
_STEP_RE = re.compile(r"^\s*(Given|When|Then|And|But)\b", re.I)


def step_signature(step_texts: Iterable[str]) -> Optional[str]:
	"""Quoted Examples values of the executed steps, in order. Identifies one Scenario Outline row on both sides."""
	values = [v.replace("\\", "") for s in step_texts for v in _QUOTED_RE.findall(str(s))]
	return "|".join(values) or None


def _allure_step_names(result: dict[str, Any]) -> list[str]:
	names: list[str] = []

	def walk(steps: Any) -> None:
		for s in steps or []:
			if isinstance(s, dict):
				if s.get("name"):
					names.append(str(s["name"]))
				walk(s.get("steps"))
	walk(result.get("steps"))
	return names


def retina_step_texts(item: Any) -> list[str]:
	"""Gherkin step actions found anywhere in a RETINA test run item (field layout varies per tracker)."""
	found: list[str] = []

	def walk(v: Any) -> None:
		if isinstance(v, dict):
			for x in v.values():
				walk(x)
		elif isinstance(v, list):
			for x in v:
				walk(x)
		elif isinstance(v, str) and _STEP_RE.match(v) and v not in found:
			found.append(v)
	walk(item)
	return found


def _normalize_allure_status(status: Any) -> str:
	value = str(status or "unknown").strip().lower()
	return value if value in ALLURE_STATUSES else "unknown"


def _internal_tcid(result: dict[str, Any]) -> Optional[str]:
	for label in result.get("labels") or []:
		if str(label.get("name", "")).replace(" ", "").lower() == "internaltcid":
			return str(label.get("value") or "").strip() or None
	return None


def _param_tcid(result: dict[str, Any]) -> Optional[str]:
	for param in result.get("parameters") or []:
		if str(param.get("name", "")).replace(" ", "").lower() == "tcid":
			return str(param.get("value") or "").strip().strip('"') or None
	return None


def comparable_status(status: Optional[str]) -> Optional[str]:
	"""RETINA has no 'broken' conclusion; the importer records Allure 'broken' as Failed."""
	return "failed" if status == "broken" else status


def normalize_retina_result(value: Optional[str]) -> str:
	if not value:
		return "unknown"
	return RETINA_TO_ALLURE.get(value.strip().lower(), "unknown")


def parse_timeline(records: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
	"""Map each category to its Upload / Formal Cleanup timeline records."""
	categories: dict[str, dict[str, Any]] = {}
	for record in records:
		name = record.get("name") or ""
		if record.get("type") != "Task":
			continue
		if name.startswith(UPLOAD_PREFIX) and name.endswith(UPLOAD_SUFFIX):
			category = name[len(UPLOAD_PREFIX):-len(UPLOAD_SUFFIX)]
			slot = "upload"
		elif name.startswith(CLEANUP_PREFIX):
			category = name[len(CLEANUP_PREFIX):]
			slot = "cleanup"
		else:
			continue
		log = record.get("log") or {}
		categories.setdefault(category, {})[slot] = {
			"result": (record.get("result") or record.get("state") or "").lower(),
			"logId": log.get("id"),
		}
	return categories


def parse_upload_log(text: str) -> dict[str, Any]:
	root_ids = ROOT_ID_RE.findall(text)
	statuses = HTTP_STATUS_RE.findall(text)
	formality = FORMALITY_RE.search(text)
	return {
		"rootTestRunItemId": int(root_ids[-1]) if root_ids else None,
		"httpStatus": int(statuses[-1]) if statuses else None,
		"formality": formality.group(1) if formality else None,
	}


def parse_cleanup_log(text: str) -> dict[str, Any]:
	values = {key: int(value) for key, value in CLEANUP_INT_RE.findall(text)}
	removed: dict[str, int] = {}
	match = CLEANUP_REMOVED_RE.search(text)
	if match:
		try:
			removed = {k: int(v) for k, v in json.loads(match.group(1)).items()}
		except (ValueError, TypeError):
			removed = {}
	return {"kept": values.get("kept"), "total": values.get("total_results"), "removedByStatus": removed}


def is_formal(category_records: dict[str, Any], upload_log: Optional[dict[str, Any]]) -> bool:
	cleanup = category_records.get("cleanup")
	if cleanup and cleanup.get("result") not in ("", "skipped"):
		return True
	return bool(upload_log and (upload_log.get("formality") or "").lower() == "formal")


def expected_count(artifact: Optional[dict[str, Any]], formal: bool, cleanup: Optional[dict[str, Any]]) -> Optional[int]:
	"""How many tests should appear in RETINA for this category."""
	if formal:
		if artifact is not None:
			return sum(artifact["byStatus"].get(s, 0) for s in DEFAULT_KEEP_STATUSES)
		if cleanup and cleanup.get("kept") is not None:
			return cleanup["kept"]
		return None
	return artifact["unique"] if artifact is not None else None


def expected_by_status(artifact: Optional[dict[str, Any]], formal: bool) -> dict[str, int]:
	if artifact is None:
		return {}
	if formal:
		return {s: n for s, n in artifact["byStatus"].items() if s in DEFAULT_KEEP_STATUSES}
	return dict(artifact["byStatus"])


def build_category_report(
	category: str,
	records: dict[str, Any],
	formal: bool,
	artifact: Optional[dict[str, Any]],
	upload: Optional[dict[str, Any]],
	cleanup: Optional[dict[str, Any]],
	retina: Optional[dict[str, Any]],
	retina_error: Optional[str] = None,
) -> dict[str, Any]:
	upload_record = records.get("upload") or {}
	upload_result = upload_record.get("result", "")
	expected = expected_count(artifact, formal, cleanup)
	exp_status = expected_by_status(artifact, formal)
	notes: list[str] = []

	if artifact is None:
		notes.append("Allure artifact could not be downloaded; expected count is taken from logs only.")
	elif artifact["duplicates"]:
		notes.append(f"{artifact['duplicates']} duplicate result file(s) collapsed to latest attempt.")
	if artifact and artifact["unparseable"]:
		notes.append(f"{artifact['unparseable']} result file(s) could not be parsed.")
	if formal and cleanup and artifact is not None and cleanup.get("kept") is not None and cleanup["kept"] != expected:
		notes.append(f"Formal cleanup kept {cleanup['kept']} file(s) but artifact has {expected} unique passed test(s).")

	actual = retina["total"] if retina else None
	if formal and cleanup and cleanup.get("kept") == 0:
		verdict = VERDICT_SKIPPED_NO_PASSED
		notes.append("No passed results after formal cleanup; category intentionally not synced.")
	elif not upload_result or upload_result == "skipped":
		verdict = VERDICT_NOT_UPLOADED if artifact is not None else VERDICT_NO_ARTIFACT
	elif upload_result not in ("succeeded", "succeededwithissues"):
		verdict = VERDICT_UPLOAD_FAILED
	elif not upload or upload.get("rootTestRunItemId") is None:
		verdict = VERDICT_NO_ROOT_ID
		notes.append("Upload succeeded but rootTestRunItemId was not found in the log.")
	elif retina is None:
		verdict = VERDICT_RETINA_ERROR
		if retina_error:
			notes.append(retina_error)
	else:
		same_total = expected is not None and actual == expected
		same_status = not exp_status or _status_equal(exp_status, retina["byStatus"])
		verdict = VERDICT_MATCH if same_total and same_status else VERDICT_MISMATCH
		if same_total and not same_status:
			notes.append("Totals match but status distribution differs.")

	missing, extra = _name_diff(artifact, retina, formal)
	return {
		"category": category,
		"formal": formal,
		"uploadResult": upload_result or None,
		"pipeline": {
			"resultFiles": artifact["resultFiles"] if artifact else None,
			"unique": artifact["unique"] if artifact else None,
			"byStatus": artifact["byStatus"] if artifact else {},
			"cleanupKept": cleanup.get("kept") if cleanup else None,
			"cleanupRemoved": cleanup.get("removedByStatus") if cleanup else {},
			"expected": expected,
			"expectedByStatus": exp_status,
		},
		"retina": {
			"rootTestRunItemId": upload.get("rootTestRunItemId") if upload else None,
			"name": retina.get("name") if retina else None,
			"total": actual,
			"byStatus": retina["byStatus"] if retina else {},
		},
		"delta": (actual - expected) if actual is not None and expected is not None else None,
		"verdict": verdict,
		"missingInRetina": missing,
		"extraInRetina": extra,
		"tests": compare_tests(artifact, retina, formal),
		"notes": notes,
	}


def _status_equal(expected: dict[str, int], actual: dict[str, int]) -> bool:
	if set(actual) <= {"unknown"}:
		# RETINA result field not readable; only totals can be compared.
		return True
	exp_f, act_f = Counter(), Counter()
	for k, v in expected.items():
		exp_f[comparable_status(k)] += v
	for k, v in actual.items():
		act_f[comparable_status(k)] += v
	return all(exp_f.get(k, 0) == act_f.get(k, 0) for k in set(exp_f) | set(act_f))


def _short_name(name: str) -> str:
	return re.split(r"[.#/\\]", name.strip())[-1].strip().lower()


def _retina_title(name: str) -> str:
	# RETINA test runs are named "<Allure test name>_<release version>", e.g. "..._1.2".
	return re.sub(r"_\d+(\.\d+)*$", "", name.strip()).lower()


def _name_diff(artifact: Optional[dict[str, Any]], retina: Optional[dict[str, Any]], formal: bool) -> tuple[list[str], list[str]]:
	comparison = compare_tests(artifact, retina, formal)
	missing = [f"{c['name']} [{c['allureStatus']}]" for c in comparison if c["state"] == "MISSING"]
	extra = [c["name"] for c in comparison if c["state"] == "EXTRA"]
	return missing[:200], extra[:200]


def compare_tests(artifact: Optional[dict[str, Any]], retina: Optional[dict[str, Any]], formal: bool) -> list[dict[str, Any]]:
	"""Pair every expected Allure test with a RETINA test run by normalized name."""
	if not artifact or not retina or not retina.get("tests"):
		return []
	expected_tests = [t for t in artifact["tests"] if not formal or t["status"] in DEFAULT_KEEP_STATUSES]
	pool: dict[str, list[dict[str, Any]]] = {}
	for t in retina["tests"]:
		pool.setdefault(_retina_title(str(t["name"])), []).append(t)
	group_size = Counter(_retina_title(str(t.get("title") or _short_name(str(t["name"])))) for t in expected_tests)
	rows: list[dict[str, Any]] = []
	for t in sorted(expected_tests, key=lambda x: str(x.get("title") or x["name"]).lower()):
		display = str(t.get("title") or _short_name(str(t["name"])))
		key = _retina_title(display)
		candidates = pool.get(key)
		ambiguous = group_size[key] > 1 or len(candidates or []) > 1
		hit = None
		pairing = "title-group" if ambiguous else "unique-title"
		if candidates and t.get("stepSig"):
			exact = next((i for i, c in enumerate(candidates) if c.get("stepSig") == t["stepSig"]), None)
			if exact is not None:
				hit, pairing = candidates.pop(exact), "steps"
		if candidates and hit is None:
			# Same-title runs cannot be told apart by name; prefer a run with the same status so only
			# real count differences remain as STATUS_DIFF instead of arbitrary first-to-first pairing.
			same = next((i for i, c in enumerate(candidates) if comparable_status(c.get("status")) == comparable_status(t["status"])), 0)
			hit = candidates.pop(same)
		if hit is None:
			state = "MISSING"
		elif hit.get("status") in (None, "unknown") or comparable_status(hit.get("status")) == comparable_status(t["status"]):
			state = "MATCH"
		else:
			state = "STATUS_DIFF"
		rows.append({"name": display, "allureStatus": t["status"], "tcid": t.get("tcid"), "runTcid": t.get("runTcid"), "retinaId": hit.get("id") if hit else None,
					 "retinaStatus": hit.get("raw") if hit else None, "state": state, "fullName": t.get("fullName"), "attempts": t.get("attempts"),
					 "retinaName": hit.get("name") if hit else None, "retinaTestCase": hit.get("testCase") if hit else None,
					 "pairing": pairing, "titleGroupSize": group_size[key], "stepSig": t.get("stepSig"),
					 "retinaStepSig": hit.get("stepSig") if hit else None})
	for leftovers in pool.values():
		for hit in leftovers:
			rows.append({"name": str(hit["name"]), "allureStatus": None, "tcid": None, "retinaId": hit.get("id"),
						 "retinaStatus": hit.get("raw"), "state": "EXTRA", "retinaName": hit.get("name"), "retinaTestCase": hit.get("testCase")})
	return rows


_GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_SCENARIO_RE = re.compile(r"^(Scenario Outline|Scenario Template|Scenario|Example):\s*(.*)$")


def _valid_tcid(value: Optional[str]) -> Optional[str]:
	return value.upper() if value and _GUID_RE.match(value.strip()) else None


def parse_feature(text: str, path: str = "") -> list[dict[str, Any]]:
	"""Expand a Gherkin feature into executable test cases (one per Examples row)."""
	cases: list[dict[str, Any]] = []
	feature_tags: list[str] = []
	pending: list[str] = []
	scenario: Optional[dict[str, Any]] = None
	examples_tags: list[str] = []
	header: Optional[list[str]] = None
	in_examples = False

	def emit(row: Optional[dict[str, str]]) -> None:
		assert scenario is not None
		tags = feature_tags + scenario["tags"] + (examples_tags if row is not None else [])
		internal = next((t.split(":", 1)[1] for t in tags if t.lower().startswith("internaltcid:")), None)
		internal_tag = internal
		if internal and row:
			internal = re.sub(r"<(\w+)>", lambda m: row.get(m.group(1), m.group(0)), internal)
		run_tcid = None
		if row:
			run_tcid = next((v for k, v in row.items() if k.replace(" ", "").lower() == "tcid"), None)
		cases.append({
			"title": scenario["title"],
			"file": path,
			"line": scenario["line"],
			"tags": [t.split(":", 1)[0].lower() for t in tags],
			"internalTcid": internal,
			"internalTag": internal_tag,
			"runTcid": run_tcid,
			"ignored": any(t.lower() == "ignore" for t in tags),
			"creationDate": next((t.split(":", 1)[1] for t in tags if t.lower().startswith("creationdate:")), None),
			"owner": next((t.split(":", 1)[1] for t in reversed(tags) if t.lower().startswith("owner:")), None),
		})

	def close() -> None:
		nonlocal scenario
		if scenario is not None and not scenario["outline"]:
			emit(None)
		scenario = None

	for number, raw in enumerate(text.splitlines(), 1):
		line = raw.strip()
		if not line or line.startswith("#"):
			continue
		if line.startswith("@"):
			pending += [t[1:] for t in line.split() if t.startswith("@")]
			continue
		if line.startswith("Feature:"):
			feature_tags, pending = pending, []
			continue
		match = _SCENARIO_RE.match(line)
		if match:
			close()
			scenario = {"title": match.group(2).strip(), "tags": pending, "line": number, "outline": match.group(1) != "Scenario" and match.group(1) != "Example"}
			pending, in_examples, header = [], False, None
			continue
		if line.startswith(("Examples:", "Scenarios:")):
			examples_tags, pending, in_examples, header = pending, [], True, None
			continue
		if line.startswith(("Background:", "Rule:")):
			close()
			pending, in_examples = [], False
			continue
		if line.startswith("|") and in_examples and scenario is not None:
			cells = [c.strip() for c in line.strip("|").split("|")]
			if header is None:
				header = cells
			else:
				emit(dict(zip(header, cells)))
			continue
		if not line.startswith("|"):
			in_examples = False
	close()
	return cases


def parse_feature_zip(data: bytes) -> list[dict[str, Any]]:
	cases: list[dict[str, Any]] = []
	with zipfile.ZipFile(io.BytesIO(data)) as archive:
		for name in archive.namelist():
			if name.lower().endswith(".feature"):
				cases += parse_feature(archive.read(name).decode("utf-8-sig", "replace"), name)
	return cases


def codebase_cases_for(cases: list[dict[str, Any]], category: str) -> list[dict[str, Any]]:
	tag = category.lower()
	return [c for c in cases if tag in c["tags"]]


def attach_codebase(report: dict[str, Any], cases: Optional[list[dict[str, Any]]], source: str) -> None:
	"""Join codebase cases (latest branch) with pipeline/RETINA rows by runtime TcId, InternalTcId, then title."""
	if cases is None:
		report["codebase"] = None
		return
	active = [c for c in cases if not c["ignored"]]
	by_tcid: dict[str, list[dict[str, Any]]] = {}
	by_title: dict[str, list[dict[str, Any]]] = {}
	for c in active:
		for key in {_valid_tcid(c["runTcid"]), _valid_tcid(c["internalTcid"])} - {None}:
			by_tcid.setdefault(key, []).append(c)
		by_title.setdefault(_retina_title(c["title"]), []).append(c)
	used: set[int] = set()

	def take(pool: Optional[list[dict[str, Any]]]) -> Optional[dict[str, Any]]:
		for c in pool or []:
			if id(c) not in used:
				used.add(id(c))
				return c
		return None

	rows = [r for r in report.get("tests") or [] if r["state"] != "NOT_IN_PIPELINE"]
	for row in rows:
		hit = None
		if row.get("allureStatus") is not None:
			hit = take(by_tcid.get(_valid_tcid(row.get("runTcid")) or "")) or take(by_tcid.get(_valid_tcid(row.get("tcid")) or ""))
		hit = hit or take(by_title.get(_retina_title(str(row["name"]))))
		if hit is None and row.get("allureStatus") is not None:
			# Scenario exists on main but its case was already paired with another result sharing the same ID.
			shared = (by_tcid.get(_valid_tcid(row.get("runTcid")) or "") or by_tcid.get(_valid_tcid(row.get("tcid")) or "") or [None])[0]
			if shared is not None:
				row["sharedCodebaseCase"] = True
				hit = shared
		row["inCodebase"] = hit is not None
		row["codebaseFile"] = f"{hit['file']}:{hit['line']}" if hit else None
		row["codebaseTcid"] = (hit.get("runTcid") or hit.get("internalTcid")) if hit else None
		row["codebase"] = _cb_view(hit)
		row["invalidTcid"] = bool(hit) and not (_valid_tcid(hit["runTcid"]) or _valid_tcid(hit["internalTcid"]))
	for c in active:
		if id(c) not in used:
			rows.append({"name": c["title"], "allureStatus": None, "retinaStatus": None, "retinaId": None, "tcid": c["internalTcid"],
						 "runTcid": c["runTcid"], "state": "NOT_IN_PIPELINE", "inCodebase": True,
						 "codebaseTcid": c["runTcid"] or c["internalTcid"], "codebase": _cb_view(c),
												  "invalidTcid": not (_valid_tcid(c["runTcid"]) or _valid_tcid(c["internalTcid"]))})
	diagnose(rows, active)
	report["tests"] = rows
	report["issues"] = sum(1 for r in rows if r["state"] != "MATCH")
	invalid = [c for c in active if not (_valid_tcid(c["runTcid"]) or _valid_tcid(c["internalTcid"]))]
	report["codebase"] = {
		"source": source,
		"total": len(active),
		"ignored": len(cases) - len(active),
		"notInPipeline": sum(1 for r in rows if r["state"] == "NOT_IN_PIPELINE"),
		"notInCodebase": sum(1 for r in rows if r.get("allureStatus") is not None and not r["inCodebase"]),
		"invalidTcid": [f"{c['title']} ({c['file']}:{c['line']}) -> {c['runTcid'] or c['internalTcid'] or 'none'}" for c in invalid][:50],
	}


# What each finding is called on the page and in the Excel report, and how serious it is:
#   error   - the pipeline and RETINA cannot agree until it is fixed
#   warning - most likely wrong: worth a look
#   info    - expected, nothing to fix
# The order is the priority: the most specific, most actionable cause first (a test's first finding is its headline).
FINDINGS: dict[str, tuple[str, str]] = {
	"CB_HARDCODED_LABEL": ("Hard-coded InternalTcId", "error"),
	"DUPLICATE_TCID_CODEBASE": ("Same TcId in several scenarios", "error"),
	"DUPLICATE_TCID_PIPELINE": ("Same TcId in several results", "error"),
	"CB_INVALID_GUID": ("ID in the codebase is not a GUID", "error"),
	"PIPE_INVALID_LABEL": ("Published with an invalid InternalTcId", "error"),
	"DUPLICATE_INTERNALTCID_CODEBASE": ("Same InternalTcId in several scenarios", "error"),
	"DUPLICATE_LABEL_PIPELINE": ("Same InternalTcId in several results", "error"),
	"CB_NO_INTERNALTCID": ("No @InternalTcId tag", "error"),
	"PIPE_NO_TCID": ("Result has no TcId", "warning"),
	"ID_CONSUMED_BY_OTHER": ("Its ID was taken by another test", "error"),
	"TCID_DRIFT": ("TcId changed on main since the run", "warning"),
	"DUPLICATE_TITLE_PIPELINE": ("Several results with the same title", "warning"),
	"RETINA_NOT_CREATED": ("No test run in RETINA", "error"),
	"STATUS_DIFF": ("Result differs in RETINA", "warning"),
	"RETINA_EXTRA": ("In RETINA, but not in this run", "warning"),
	"NOT_EXECUTED": ("Not run by the pipeline", "warning"),
	"ADDED_AFTER_RUN": ("Added after this run", "info"),
	"NOT_ON_MAIN": ("No longer on main", "info"),
}


def finding(code: str, problem: str, fix: str) -> dict[str, str]:
	title, severity = FINDINGS.get(code, (code.replace("_", " ").capitalize(), "warning"))
	rank = list(FINDINGS).index(code) if code in FINDINGS else len(FINDINGS)
	return {"code": code, "title": title, "severity": severity, "rank": rank, "problem": problem, "fix": fix}


def explain_not_run(row: dict[str, Any], queue_time: Optional[str], commits: list[dict[str, Any]]) -> None:
	"""Replace the generic NOT_EXECUTED finding with evidence from git history / @CreationDate."""
	found = next((f for f in row.get("findings") or [] if f["code"] == "NOT_EXECUTED"), None)
	if not found or not queue_time:
		return
	run_day = queue_time[:16].replace("T", " ")
	created = ((row.get("codebase") or {}).get("creationDate") or "").strip()
	after = [c for c in commits if (c.get("date") or "") > queue_time]
	if after:
		c = after[-1]
		found.update(finding("ADDED_AFTER_RUN",
			f"Its feature file changed on main after this run started ({run_day} UTC): commit {c['id']} on "
			f"{(c['date'] or '')[:16].replace('T', ' ')} by {c['author']}, '{c['message']}'.",
			"Nothing to fix: the next run on main runs it and imports it to RETINA."))
		row["notRunReason"] = f"Added after the run ({c['id']}, {(c['date'] or '')[:10]})"
	elif created and created > queue_time[:10]:
		found.update(finding("ADDED_AFTER_RUN",
			f"Its @CreationDate:{created} is after this run started ({run_day} UTC).",
			"Nothing to fix: the next run on main runs it and imports it to RETINA."))
		row["notRunReason"] = f"Created {created}, after the run"
	else:
		found["problem"] = (f"The scenario was on main before this run started ({run_day} UTC)" +
			(f", @CreationDate:{created}" if created else "") + ", but the pipeline produced no Allure result for it.")
		found["fix"] = "Check the pipeline's category filter and tags, test discovery, or whether the test host crashed on this feature."
		row["notRunReason"] = "On main before the run, no result"
	row["problem"] = " ".join(f["problem"] for f in row["findings"])
	row["fix"] = " ".join(dict.fromkeys(f["fix"] for f in row["findings"]))


def _cb_view(case: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
	if not case:
		return None
	return {"file": f"{case['file']}:{case['line']}", "title": case["title"], "runTcid": case.get("runTcid"),
			"internalTag": case.get("internalTag"), "internalTcid": case.get("internalTcid"), "ignored": case.get("ignored"),
			"creationDate": case.get("creationDate"), "owner": case.get("owner")}


def _key(value: Optional[str]) -> Optional[str]:
	return str(value).strip().upper() if value else None


def _evidence(rows: list[dict[str, Any]], cases: list[dict[str, Any]]) -> dict[str, Any]:
	"""Index every identity (TcId, InternalTcId, title) across codebase, pipeline and RETINA."""
	cb_run: dict[str, list[dict[str, Any]]] = {}
	cb_label: dict[str, list[dict[str, Any]]] = {}
	cb_title: dict[str, list[dict[str, Any]]] = {}
	for c in cases:
		if c.get("runTcid"):
			cb_run.setdefault(_key(c["runTcid"]), []).append(c)
		if c.get("internalTcid"):
			cb_label.setdefault(_key(c["internalTcid"]), []).append(c)
		cb_title.setdefault(_retina_title(c["title"]), []).append(c)
	pipe = [r for r in rows if r.get("allureStatus") is not None]
	pipe_run: dict[str, list[dict[str, Any]]] = {}
	pipe_label: dict[str, list[dict[str, Any]]] = {}
	pipe_title: dict[str, list[dict[str, Any]]] = {}
	for r in pipe:
		if r.get("runTcid"):
			pipe_run.setdefault(_key(r["runTcid"]), []).append(r)
		if r.get("tcid"):
			pipe_label.setdefault(_key(r["tcid"]), []).append(r)
		pipe_title.setdefault(_retina_title(str(r["name"])), []).append(r)
	retina_title: dict[str, list[dict[str, Any]]] = {}
	for r in rows:
		if r.get("retinaId"):
			retina_title.setdefault(_retina_title(str(r.get("retinaName") or r["name"])), []).append(r)
	return {"cbRun": cb_run, "cbLabel": cb_label, "cbTitle": cb_title, "pipeRun": pipe_run,
			"pipeLabel": pipe_label, "pipeTitle": pipe_title, "retinaTitle": retina_title}


def _who(items: list[dict[str, Any]], limit: int = 4) -> str:
	names = []
	for i in items[:limit]:
		where = i.get("file") and f" ({i['file']}:{i['line']})" or ""
		names.append(f"'{i.get('title') or i.get('name')}'{where}")
	more = f" +{len(items) - limit} more" if len(items) > limit else ""
	return "; ".join(names) + more


def diagnose(rows: list[dict[str, Any]], cases: Optional[list[dict[str, Any]]] = None) -> None:
	"""Attach evidence-based findings ('findings', 'problem', 'fix') to every non-matching row. Each finding has a
	code, a title and a severity (FINDINGS), what is wrong (problem) and what to do (fix)."""
	ev = _evidence(rows, cases or [])
	for r in rows:
		state = r["state"]
		run, label = _key(r.get("runTcid")), _key(r.get("tcid"))
		cb = r.get("codebase") or {}
		cb_run, cb_label = _key(cb.get("runTcid")), _key(cb.get("internalTcid"))
		title = _retina_title(str(r["name"]))
		findings: list[dict[str, str]] = []

		def add(code: str, problem: str, fix: str) -> None:
			findings.append(finding(code, problem, fix))

		if state != "MATCH" or r.get("invalidTcid"):
			# --- codebase: the scenario's own IDs ---
			for value, kind in ((cb_label, "InternalTcId"), (cb_run, "TcId")):
				if value and not _valid_tcid(value):
					add("CB_INVALID_GUID", f"In the codebase its {kind} is '{value}', which is not a GUID ({cb.get('file')}).",
						f"Replace '{value}' with a new GUID in {cb.get('file')}.")
			if cb and not cb.get("internalTag"):
				add("CB_NO_INTERNALTCID", f"The scenario has no @InternalTcId tag, so the importer cannot link its result to a RETINA test case ({cb.get('file')}).",
					"Add @InternalTcId:<TcId> above the scenario.")
			if cb.get("internalTag") and "<" not in str(cb.get("internalTag")) and cb_run and cb_label and cb_run != cb_label:
				add("CB_HARDCODED_LABEL", f"@InternalTcId is fixed to '{cb.get('internalTag')}', but this Examples row's TcId is '{cb.get('runTcid')}': "
					"every row of the outline is imported under the same ID.",
					"Write @InternalTcId:<TcId>, so that each Examples row is imported with its own TcId.")
			if (cb_run or run) and len(ev["cbRun"].get(cb_run or run, [])) > 1:
				add("DUPLICATE_TCID_CODEBASE", f"TcId {cb_run or run} is used by {len(ev['cbRun'][cb_run or run])} scenarios: {_who(ev['cbRun'][cb_run or run])}. "
					"RETINA keeps one test run per ID, so they overwrite each other.",
					"Give each of these scenarios (or Examples rows) its own new GUID.")
			if cb_label and len(ev["cbLabel"].get(cb_label, [])) > 1 and _valid_tcid(cb_label):
				add("DUPLICATE_INTERNALTCID_CODEBASE", f"InternalTcId {cb_label} is shared by {len(ev['cbLabel'][cb_label])} scenarios: {_who(ev['cbLabel'][cb_label])}.",
					"Give each its own InternalTcId, or write @InternalTcId:<TcId>.")

			# --- pipeline: the IDs the result was published with ---
			if r.get("allureStatus") is not None:
				if run and len(ev["pipeRun"].get(run, [])) > 1:
					add("DUPLICATE_TCID_PIPELINE", f"{len(ev['pipeRun'][run])} results of this run carry TcId {run}: {_who(ev['pipeRun'][run])}. "
						"RETINA keeps one test run per ID, so only one of them shows there.",
						"Make the TcId unique in the feature files of these results.")
				if label and len(ev["pipeLabel"].get(label, [])) > 1:
					add("DUPLICATE_LABEL_PIPELINE", f"{len(ev['pipeLabel'][label])} results of this run share InternalTcId '{r.get('tcid')}': {_who(ev['pipeLabel'][label])}.",
						"Give every result its own InternalTcId.")
				if label and not _valid_tcid(label):
					add("PIPE_INVALID_LABEL", f"The result was published with InternalTcId '{r.get('tcid')}', which is not a GUID, so RETINA cannot link it.",
						"Fix the @InternalTcId tag in the feature file: Allure copies it as it is.")
				if not r.get("runTcid"):
					add("PIPE_NO_TCID", "The result has no TcId: its scenario has no TcId column in its Examples.",
						"Add a TcId column to the Examples, or make sure @InternalTcId is a valid GUID.")
				if run and cb_run and run != cb_run:
					add("TCID_DRIFT", f"The run used TcId {run}, but main now has {cb_run} for this scenario.",
						"The ID changed after the test image was built: the next run with the current image uses the new one.")
				if len(ev["pipeTitle"].get(title, [])) > 1:
					add("DUPLICATE_TITLE_PIPELINE", f"{len(ev['pipeTitle'][title])} results of this run have this title. RETINA names test runs by title, so they cannot be told apart there.",
						"Make the titles unique, for example by putting the Examples value in the title.")

			# --- RETINA ---
			if state == "MISSING" and not findings:
				add("RETINA_NOT_CREATED", "Its IDs are valid and unique, yet RETINA has no test run for this result.",
					"Look for this test in the 'Upload … to RETINA API' log, and check that its TcId exists as a test case in RETINA.")
			if state == "STATUS_DIFF":
				if r.get("pairing") == "title-group":
					add("STATUS_DIFF", f"Pipeline: {r.get('allureStatus')}, RETINA: {r.get('retinaStatus')}. {r.get('titleGroupSize')} results share this title, so they are "
						"paired by title only: RETINA has fewer results with this outcome than the pipeline, but which one is off cannot be told.",
						"Make the titles unique; until then compare how many results of this title have each outcome, not single rows.")
				else:
					add("STATUS_DIFF", f"Pipeline: {r.get('allureStatus')}, RETINA: {r.get('retinaStatus')}.",
						"If a duplicate ID is listed above, RETINA holds another test's result; otherwise import this category again.")
			if state == "EXTRA":
				same = ev["cbTitle"].get(_retina_title(str(r.get("retinaName") or r["name"])), [])
				add("RETINA_EXTRA", f"RETINA has a test run '{r.get('retinaName') or r['name']}' that matches no result of this run." +
					(f" The codebase has {_who(same)}." if same else " Main has no scenario with that title."),
					"Usually a duplicate title or ID in the same import, or left over from an earlier import into this root run.")
			if state == "NOT_IN_PIPELINE":
				other = [p for p in ev["pipeRun"].get(cb_run or "", []) + ev["pipeLabel"].get(cb_label or "", []) if p is not r]
				if other:
					add("ID_CONSUMED_BY_OTHER", f"Another result of this run has its TcId or InternalTcId: {_who(other)}.",
						"Duplicate ID: give this scenario its own GUID.")
				else:
					add("NOT_EXECUTED", "This run has no result with its TcId, InternalTcId or title.",
						"It was added after the test image was built, left out by the tags, or not discovered: the next run with the current image should run it.")
			if r.get("allureStatus") is not None and r.get("inCodebase") is False:
				add("NOT_ON_MAIN", "The pipeline ran it, but main has no scenario with its TcId, InternalTcId or title any more.",
					"Renamed or removed after the run, or its TcId changed: nothing to do if that was intended.")

		r["findings"] = findings
		r["problem"] = " ".join(f["problem"] for f in findings) or None
		r["fix"] = " ".join(dict.fromkeys(f["fix"] for f in findings)) or None


def summarize_run(categories: list[dict[str, Any]]) -> dict[str, Any]:
	verdicts = Counter(c["verdict"] for c in categories)
	expected = sum(c["pipeline"]["expected"] or 0 for c in categories if c["verdict"] in (VERDICT_MATCH, VERDICT_MISMATCH))
	actual = sum(c["retina"]["total"] or 0 for c in categories if c["verdict"] in (VERDICT_MATCH, VERDICT_MISMATCH))
	problems = sum(n for v, n in verdicts.items() if v not in (VERDICT_MATCH, VERDICT_SKIPPED_NO_PASSED, VERDICT_NO_ARTIFACT))
	return {
		"categories": len(categories),
		"verdicts": dict(verdicts),
		"expectedTotal": expected,
		"retinaTotal": actual,
		"status": "OK" if categories and problems == 0 else ("EMPTY" if not categories else "ISSUES"),
	}
