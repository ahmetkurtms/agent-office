"""Build a downloadable Excel (.xlsx) RETINA sync report from an analyzed run (stdlib only)."""

from __future__ import annotations

import io
import zipfile
from typing import Any, Optional
from xml.sax.saxutils import escape

# Most specific / actionable cause first; the first match is the headline solution for a test.
PRIORITY = [
	"CB_HARDCODED_LABEL", "DUPLICATE_TCID_CODEBASE", "DUPLICATE_TCID_PIPELINE", "CB_INVALID_GUID", "PIPE_INVALID_LABEL",
	"DUPLICATE_INTERNALTCID_CODEBASE", "DUPLICATE_LABEL_PIPELINE", "CB_NO_INTERNALTCID", "PIPE_NO_TCID",
	"ID_CONSUMED_BY_OTHER", "TCID_DRIFT", "DUPLICATE_TITLE_PIPELINE", "RETINA_NOT_CREATED", "STATUS_DIFF",
	"RETINA_EXTRA", "NOT_EXECUTED", "NOT_ON_MAIN",
]

STATE_TEXT = {
	"MISSING": "Missing in RETINA",
	"STATUS_DIFF": "Result differs",
	"EXTRA": "Extra in RETINA",
	"NOT_IN_PIPELINE": "Not executed",
	"MATCH": "Synced (ID problem)",
}

CAUSE_NAME = {
	"CB_HARDCODED_LABEL": "Hard-coded InternalTcId",
	"DUPLICATE_TCID_CODEBASE": "Duplicate TcId (codebase)",
	"DUPLICATE_TCID_PIPELINE": "Duplicate TcId (pipeline)",
	"CB_INVALID_GUID": "Invalid GUID (codebase)",
	"PIPE_INVALID_LABEL": "Invalid GUID (pipeline)",
	"DUPLICATE_INTERNALTCID_CODEBASE": "Duplicate InternalTcId (codebase)",
	"DUPLICATE_LABEL_PIPELINE": "Duplicate InternalTcId (pipeline)",
	"CB_NO_INTERNALTCID": "Missing InternalTcId",
	"PIPE_NO_TCID": "Missing TcId",
	"ID_CONSUMED_BY_OTHER": "ID used by another test",
	"TCID_DRIFT": "TcId changed on main",
	"DUPLICATE_TITLE_PIPELINE": "Duplicate test title",
	"RETINA_NOT_CREATED": "Not created in RETINA",
	"STATUS_DIFF": "Result differs",
	"RETINA_EXTRA": "Extra in RETINA",
	"NOT_EXECUTED": "Not executed",
	"NOT_ON_MAIN": "Not on main",
}

COLUMNS = [
	("Test Category", 22), ("RETINA Category Run", 16), ("Test Case Name", 60), ("Owner", 16),
	("Pipeline Result (Allure)", 14), ("RETINA Result", 14), ("RETINA Test Run", 16), ("RETINA Test Case", 16),
	("Pipeline/RETINA Pairing", 26),
	("Solution", 70), ("Issue", 20), ("Root Cause", 26), ("Also Affected By", 30),
	("TcId (Pipeline)", 40), ("InternalTcId (Pipeline)", 40), ("Feature File (main)", 60),
]


def _issue_link(base: Optional[str], item_id: Any) -> Any:
	if not item_id:
		return ""
	return ("link", str(item_id), f"{base}/issue/{item_id}") if base else str(item_id)


def _rank(code: str) -> int:
	return PRIORITY.index(code) if code in PRIORITY else len(PRIORITY)


def primary(test: dict[str, Any]) -> Optional[dict[str, str]]:
	findings = test.get("findings") or []
	return min(findings, key=lambda f: _rank(f["code"])) if findings else None


def build_rows(report: dict[str, Any]) -> list[list[Any]]:
	"""One row per test with a sync issue. Cells are str or ("link", text, url)."""
	rows = []
	for c in report.get("categories", []):
		retina = c.get("retina") or {}
		run_id = retina.get("rootTestRunItemId")
		run_cell = ("link", str(run_id), retina["url"]) if run_id and retina.get("url") else (str(run_id) if run_id else "not uploaded")
		base = retina["url"].rsplit("/issue/", 1)[0] if retina.get("url") else None
		issues = [t for t in c.get("tests") or [] if t["state"] != "MATCH" or t.get("findings")]
		issues.sort(key=lambda t: (_rank((primary(t) or {}).get("code", "")), t["name"]))
		for t in issues:
			f = primary(t)
			cb = t.get("codebase") or {}
			solution = f"{f['problem']}\n→ {f['fix']}" if f else (t.get("fix") or t.get("problem") or "")
			others = []
			for x in t.get("findings") or []:
				name = CAUSE_NAME.get(x["code"], x["code"])
				if x is not f and name not in others:
					others.append(name)
			tc = (t.get("retinaTestCase") or [{}])[0].get("id") if t.get("retinaTestCase") else None
			rows.append([
				c["category"], run_cell, t["name"], cb.get("owner") or "",
				t.get("allureStatus") or "not run", t.get("retinaStatus") or ("no test run" if t.get("allureStatus") else ""),
				_issue_link(base, t.get("retinaId")), _issue_link(base, tc),
				(("ambiguous: 1 of %s same-title results" % t.get("titleGroupSize")) if t.get("pairing") == "title-group" else "exact (unique title)") if t.get("retinaId") and t.get("allureStatus") else "",
				solution, STATE_TEXT.get(t["state"], t["state"]), CAUSE_NAME.get(f["code"], f["code"]) if f else "",
				", ".join(others),
				t.get("runTcid") or cb.get("runTcid") or "",
				t.get("tcid") or cb.get("internalTag") or "",
				cb.get("file") or "",
			])
	return rows


NOT_RUN_COLUMNS = [
	("Test Category", 22), ("Test Case Name", 60), ("Owner", 16), ("Why Not Run", 34),
	("TcId", 40), ("InternalTcId", 40), ("@CreationDate", 14), ("Feature File", 60),
]

SUMMARY_COLUMNS = [
	("Test Category", 22), ("RETINA Category Run", 20), ("Codebase", 10), ("Pipeline", 10), ("RETINA", 10),
	("Verdict", 12), ("Missing in RETINA", 12), ("Result Differs", 12), ("Extra in RETINA", 12), ("Not Run", 10), ("Status", 14),
]


def _run_cell(c: dict[str, Any]) -> Any:
	retina = c.get("retina") or {}
	run_id = retina.get("rootTestRunItemId")
	return ("link", str(run_id), retina["url"]) if run_id and retina.get("url") else (str(run_id) if run_id else "not uploaded")


def build_not_run_rows(report: dict[str, Any]) -> list[list[Any]]:
	"""Test cases on main with no pipeline result (therefore not in RETINA)."""
	rows = []
	for c in report.get("categories", []):
		for t in sorted((t for t in c.get("tests") or [] if t["state"] == "NOT_IN_PIPELINE"), key=lambda t: t["name"]):
			f = primary(t) or {}
			cb = t.get("codebase") or {}
			rows.append([
				c["category"], t["name"], cb.get("owner") or "", t.get("notRunReason") or CAUSE_NAME.get(f.get("code", ""), f.get("code", "")),
				f.get("problem", ""), f.get("fix", ""), cb.get("runTcid") or "", cb.get("internalTag") or "",
				cb.get("creationDate") or "", cb.get("file") or "",
			])
	return rows


def build_summary_rows(report: dict[str, Any]) -> list[list[Any]]:
	rows = []
	for c in report.get("categories", []):
		tests = c.get("tests") or []
		n = lambda s: sum(1 for t in tests if t["state"] == s)
		issues = sum(1 for t in tests if t["state"] != "MATCH")
		rows.append([
			c["category"], _run_cell(c), (c.get("codebase") or {}).get("total", ""), c["pipeline"].get("expected"),
			c["retina"].get("total"), c.get("verdict"), n("MISSING"), n("STATUS_DIFF"), n("EXTRA"), n("NOT_IN_PIPELINE"),
			f"{issues} issue(s)" if issues else "OK",
		])
	return rows


def _col(i: int) -> str:
	s = ""
	i += 1
	while i:
		i, r = divmod(i - 1, 26)
		s = chr(65 + r) + s
	return s


def _cell(ref: str, value: Any, style: int) -> str:
	if isinstance(value, tuple):
		_, text, url = value
		formula = f'HYPERLINK("{url.replace(chr(34), "")}","{text}")'
		return f'<c r="{ref}" s="3" t="str"><f>{escape(formula)}</f><v>{escape(text)}</v></c>'
	if isinstance(value, int) and not isinstance(value, bool):
		return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
	if value is None:
		value = ""
	return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'


def _sheet(columns: list[tuple[str, int]], rows: list[list[Any]]) -> str:
	header = "".join(_cell(f"{_col(i)}1", name, 1) for i, (name, _) in enumerate(columns))
	body = [f'<row r="1">{header}</row>']
	for r, row in enumerate(rows, 2):
		body.append(f'<row r="{r}">' + "".join(_cell(f"{_col(i)}{r}", v, 2) for i, v in enumerate(row)) + "</row>")
	last = f"{_col(len(columns) - 1)}{max(len(rows) + 1, 1)}"
	cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, (_, w) in enumerate(columns))
	return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
			'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
			'<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
			f'<cols>{cols}</cols><sheetData>{"".join(body)}</sheetData>'
			f'<autoFilter ref="A1:{last}"/></worksheet>')


STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
		  '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
		  '<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>'
		  '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
		  '<font><u/><sz val="11"/><color rgb="FF0563C1"/><name val="Calibri"/></font></fonts>'
		  '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
		  '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E79"/><bgColor indexed="64"/></patternFill></fill></fills>'
		  '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
		  '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
		  '<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
		  '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
		  '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
		  '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="top"/></xf></cellXfs>'
		  "</styleSheet>")


def render_workbook(sheets: list[tuple[str, list[tuple[str, int]], list[list[Any]]]]) -> bytes:
	names = [escape(n[:31]) for n, _, _ in sheets]
	workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
				'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
				'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
				+ "".join(f'<sheet name="{n}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names)) +
				"</sheets><definedNames>"
				+ "".join(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">\'{n}\'!$A$1:${_col(len(cols) - 1)}${max(len(rows) + 1, 1)}</definedName>'
						  for i, (n, (_, cols, rows)) in enumerate(zip(names, sheets))) +
				"</definedNames></workbook>")
	wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
			   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
			   + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(sheets))) +
			   f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
			   "</Relationships>")
	rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
			'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
			'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
			"</Relationships>")
	types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
			 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
			 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
			 '<Default Extension="xml" ContentType="application/xml"/>'
			 '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
			 + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(sheets))) +
			 '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
			 "</Types>")
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
		z.writestr("[Content_Types].xml", types)
		z.writestr("_rels/.rels", rels)
		z.writestr("xl/workbook.xml", workbook)
		z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
		z.writestr("xl/styles.xml", STYLES)
		for i, (_, cols, rows) in enumerate(sheets):
			z.writestr(f"xl/worksheets/sheet{i + 1}.xml", _sheet(cols, rows))
	return buffer.getvalue()


def render_report(report: dict[str, Any]) -> bytes:
	sync_rows = [r for r in build_rows(report) if r[10] != STATE_TEXT["NOT_IN_PIPELINE"]]
	return render_workbook([
		("Summary", SUMMARY_COLUMNS, build_summary_rows(report)),
		("Sync Issues", COLUMNS, sync_rows),
		("Not Run (Codebase only)", NOT_RUN_COLUMNS, build_not_run_rows(report)),
	])


