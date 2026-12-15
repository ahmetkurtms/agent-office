"""The Excel export: tables, highlighted cells and charts, as a valid .xlsx."""

import io
import zipfile
from xml.etree import ElementTree as ET

import pytest

from app.export_xlsx import Workbook, render

from .test_podactions import _fleet

BOOK = {
    "sheets": [
        {"name": "Hardware", "columns": [{"label": "VM"}, {"label": "Cores"}, {"label": "CPU (%)"}, {"label": "CPU (%)"}],
         "rows": [["vm-1", 8, {"v": 12.5}, None], ["vm-2", {"v": 16, "s": "drift"}, {"v": 40}, "x<&>\x01"]]},
        {"name": "Specs: a/b", "columns": [{"label": "Spec"}], "rows": []},
    ],
    "charts": [{"title": "Usage", "sheet": "Hardware", "categories": 0, "series": [1, 2], "max": 100, "colors": ["#16a34a"]}],
}


def _parts(data: bytes) -> dict[str, ET.Element]:
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None
    return {n: ET.fromstring(z.read(n)) for n in z.namelist()}  # every part is well-formed XML


def test_workbook_parts():
    parts = _parts(render(Workbook.model_validate(BOOK)))
    assert {"xl/tables/table1.xml", "xl/tables/table2.xml", "xl/charts/chart1.xml", "xl/drawings/drawing1.xml",
            "xl/worksheets/sheet3.xml"} <= set(parts)
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    sheets = [s.get("name") for s in parts["xl/workbook.xml"].findall("m:sheets/m:sheet", ns)]
    assert sheets == ["Hardware", "Specs  a b", "Charts"]
    table = parts["xl/tables/table1.xml"]
    assert table.get("ref") == "A1:D3"
    assert [c.get("name") for c in table.findall("m:tableColumns/m:tableColumn", ns)] == ["VM", "Cores", "CPU (%)", "CPU (%) (2)"]
    assert parts["xl/tables/table2.xml"].get("ref") == "A1:A2"  # an empty table still has one data row
    sheet = ET.tostring(parts["xl/worksheets/sheet1.xml"], encoding="unicode")
    assert '<ns0:v>16</ns0:v>' in sheet and "x&lt;&amp;&gt;" in sheet and "\x01" not in sheet
    chart = ET.tostring(parts["xl/charts/chart1.xml"], encoding="unicode")
    assert "'Hardware'!$B$2:$B$3" in chart and "<ns0:v>12.5</ns0:v>" in chart
    assert 'val="16A34A"' in chart and 'val="E9A516"' in chart  # its own colour, then the default for the next
    types = ET.tostring(parts["[Content_Types].xml"], encoding="unicode")
    for part in parts:
        if part.startswith("xl/") and not part.endswith(".rels"):
            assert f'PartName="/{part}"' in types, part


def test_bad_requests():
    with pytest.raises(ValueError):
        render(Workbook.model_validate({**BOOK, "charts": [{"title": "x", "sheet": "Nope", "series": [1]}]}))
    with pytest.raises(ValueError):
        render(Workbook.model_validate({**BOOK, "charts": [{"title": "x", "sheet": "Hardware", "series": [9]}]}))
    with pytest.raises(ValueError):
        Workbook.model_validate({"sheets": [BOOK["sheets"][0], BOOK["sheets"][0]]})
    with pytest.raises(ValueError):
        Workbook.model_validate({**BOOK, "charts": [{"title": "x", "sheet": "Hardware", "series": [1], "colors": ["red"]}]})


def test_api(tmp_path):
    api = _fleet(tmp_path)
    r = api.post("/api/export/xlsx?filename=vm hardware.xlsx", json=BOOK)
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert 'filename="vm_hardware.xlsx"' in r.headers["content-disposition"]
    assert api.post("/api/export/xlsx", json={**BOOK, "charts": [{"title": "x", "sheet": "Nope", "series": [1]}]}).status_code == 400
