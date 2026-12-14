"""Builds an Excel workbook (.xlsx) from tables the page sends: each sheet an Excel table (banded rows, a filter
button on each header), amber / red / green cells as on the page, and native Excel charts on a sheet of their own.

Standard library only (a .xlsx is a zip of XML files), like Test Case Sync's report. The page decides what goes in
(the rows and columns it shows), so the file matches the screen.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Literal, Optional, Union
from xml.sax.saxutils import escape

from pydantic import BaseModel, Field, field_validator

MAX_ROWS = 5000
MAX_COLS = 300
MAX_SHEETS = 10
MAX_CHARTS = 12

Tone = Literal["drift", "bad", "good", "muted"]
Value = Union[str, float, int, None]


class Cell(BaseModel):
    v: Value = None
    s: Optional[Tone] = None  # amber (not what most VMs have), red, green or grey, as on the page


class Column(BaseModel):
    label: str
    width: Optional[float] = None  # in characters; default: wide enough for the header and every value
    # Excel number format for its numbers, e.g. 0.0 "GiB": the cell shows "23.5 GiB" yet stays a number
    format: Optional[str] = Field(None, max_length=40)
    align: Literal["left", "center", "right"] = "center"


class Sheet(BaseModel):
    name: str
    columns: list[Column] = Field(min_length=1, max_length=MAX_COLS)
    rows: list[list[Union[Cell, Value]]] = Field(default_factory=list, max_length=MAX_ROWS)
    freeze_cols: int = Field(1, ge=0, le=5)  # the first columns stay in view when scrolling sideways


class Chart(BaseModel):
    title: str
    sheet: str  # the sheet its data is on
    categories: int = 0  # column (0-based) with the labels, e.g. the VM names
    series: list[int] = Field(min_length=1, max_length=12)  # columns with the numbers, one bar colour each
    kind: Literal["bar", "column"] = "bar"  # bar: horizontal, for long labels
    stacked: bool = False
    max: Optional[float] = None  # e.g. 100 for percentages
    axis_title: Optional[str] = None
    colors: list[str] = Field(default_factory=list, max_length=12)  # hex RGB per series, e.g. "16A34A"

    @field_validator("colors")
    @classmethod
    def _hex(cls, colors: list[str]) -> list[str]:
        if any(not re.fullmatch(r"[0-9A-Fa-f]{6}", c.lstrip("#")) for c in colors):
            raise ValueError("colors are hex RGB, e.g. 16A34A")
        return [c.lstrip("#").upper() for c in colors]


class Workbook(BaseModel):
    sheets: list[Sheet] = Field(min_length=1, max_length=MAX_SHEETS)
    charts: list[Chart] = Field(default_factory=list, max_length=MAX_CHARTS)
    charts_sheet: str = "Charts"

    @field_validator("sheets")
    @classmethod
    def _unique_names(cls, sheets: list[Sheet]) -> list[Sheet]:
        names = [_sheet_name(s.name).lower() for s in sheets]
        if len(set(names)) != len(names):
            raise ValueError("sheet names must differ")
        return sheets


# ---------------------------------------------------------------- helpers

def _col(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA"""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _text(v: object) -> str:
    return escape(_BAD_XML.sub("", str(v)))


def _attr(v: object) -> str:
    return escape(_BAD_XML.sub("", str(v)), {'"': "&quot;"})


def _sheet_name(name: str) -> str:
    """Excel: at most 31 characters, none of []:*?/\\"""
    return re.sub(r"[\[\]:*?/\\]", " ", name).strip()[:31] or "Sheet"


def _ref(sheet: str, col: int, row1: int, row2: Optional[int] = None) -> str:
    a = f"${_col(col)}${row1}"
    return f"'{sheet.replace(chr(39), chr(39) * 2)}'!{a}" + (f":${_col(col)}${row2}" if row2 else "")


def _cell(c: Union[Cell, Value]) -> Cell:
    return c if isinstance(c, Cell) else Cell(v=c)


def _number(v: Value) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _num(v: float) -> str:
    """16000.0 -> 16000, 12.5 -> 12.5 (the XML number Excel reads)."""
    return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(v)


# ---------------------------------------------------------------- styles

FONTS = [
    '<font><sz val="11"/><name val="Calibri"/><family val="2"/></font>',
    '<font><sz val="11"/><color rgb="FF7A4F00"/><name val="Calibri"/><family val="2"/></font>',  # amber
    '<font><sz val="11"/><color rgb="FF9C2A00"/><name val="Calibri"/><family val="2"/></font>',  # red
    '<font><sz val="11"/><color rgb="FF15803D"/><name val="Calibri"/><family val="2"/></font>',  # green
    '<font><sz val="11"/><color rgb="FF7F7F7F"/><name val="Calibri"/><family val="2"/></font>',  # grey
    '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font>',  # header
    '<font><b/><sz val="14"/><name val="Calibri"/><family val="2"/></font>',  # title
]
FILLS = [
    '<fill><patternFill patternType="none"/></fill>',
    '<fill><patternFill patternType="gray125"/></fill>',
    '<fill><patternFill patternType="solid"><fgColor rgb="FFFFE699"/><bgColor indexed="64"/></patternFill></fill>',  # amber
    '<fill><patternFill patternType="solid"><fgColor rgb="FFF8CBAD"/><bgColor indexed="64"/></patternFill></fill>',  # red
]
GRID = '<color rgb="FFD0D0D0"/>'
BORDERS = [
    '<border><left/><right/><top/><bottom/><diagonal/></border>',
    f'<border><left style="thin">{GRID}</left><right style="thin">{GRID}</right><top style="thin">{GRID}</top>'
    f'<bottom style="thin">{GRID}</bottom><diagonal/></border>',
]
TONE = {None: (0, 0), "drift": (1, 2), "bad": (2, 3), "good": (3, 0), "muted": (4, 0)}  # font, fill
HEADER_FONT, TITLE_FONT = 5, 6
NUMBER = "General"  # numbers without a format of their own, as Excel shows them: 8, 7.95


class Styles:
    """The cell formats a workbook uses, numbered as Excel wants them (cellXfs), added as the sheets need them."""

    def __init__(self) -> None:
        self.formats: dict[str, int] = {}  # number format code -> its id (custom ids start at 164)
        self.xfs: dict[tuple, int] = {}
        self.xf(0, 0, 0, 0, None, False)  # 0: Excel's default

    def number_format(self, code: Optional[str]) -> int:
        if not code or code == "General":
            return 0
        if code not in self.formats:
            self.formats[code] = 164 + len(self.formats)
        return self.formats[code]

    def xf(self, font: int, fill: int, border: int, fmt: int, align: Optional[str], wrap: bool) -> int:
        key = (font, fill, border, fmt, align, wrap)
        if key not in self.xfs:
            self.xfs[key] = len(self.xfs)
        return self.xfs[key]

    def cell(self, tone: Optional[str], number_format: Optional[str], align: str, wrap: bool) -> int:
        font, fill = TONE[tone]
        return self.xf(font, fill, 1, self.number_format(number_format), align, wrap)

    def header(self) -> int:
        return self.xf(HEADER_FONT, 0, 1, 0, "center", False)

    def title(self) -> int:
        return self.xf(TITLE_FONT, 0, 0, 0, None, False)

    def xml(self) -> str:
        fmts = "".join(f'<numFmt numFmtId="{i}" formatCode="{_attr(code)}"/>' for code, i in self.formats.items())
        xfs = []
        for font, fill, border, fmt, align, wrap in self.xfs:
            attrs = f'numFmtId="{fmt}" fontId="{font}" fillId="{fill}" borderId="{border}" xfId="0"'
            attrs += "".join(f' {name}="1"' for name, on in (("applyFont", font), ("applyFill", fill),
                                                              ("applyBorder", border), ("applyNumberFormat", fmt)) if on)
            if not (align or wrap):
                xfs.append(f"<xf {attrs}/>")
                continue
            alignment = (f' horizontal="{align}"' if align else "") + ' vertical="center"' + (' wrapText="1"' if wrap else "")
            xfs.append(f'<xf {attrs} applyAlignment="1"><alignment{alignment}/></xf>')
        return (
            f'{XML}<styleSheet xmlns="{NS_MAIN}">'
            + (f'<numFmts count="{len(self.formats)}">{fmts}</numFmts>' if self.formats else "")
            + f'<fonts count="{len(FONTS)}">{"".join(FONTS)}</fonts><fills count="{len(FILLS)}">{"".join(FILLS)}</fills>'
            + f'<borders count="{len(BORDERS)}">{"".join(BORDERS)}</borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            f'<cellXfs count="{len(xfs)}">{"".join(xfs)}</cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"

LIGHT_LINE = '<c:spPr><a:ln w="6350"><a:solidFill><a:srgbClr val="D9D9D9"/></a:solidFill></a:ln></c:spPr>'

COLOURS = ["2F6FBF", "E9A516", "16A34A", "DC3C3D", "8B5CF6", "64748B", "0EA5E9", "F97316", "84CC16", "EC4899",
           "14B8A6", "A16207"]


def _headers(sheet: Sheet) -> list[str]:
    """Header texts, unique (an Excel table needs that) and on one line."""
    out: list[str] = []
    for c in sheet.columns:
        base = " ".join(c.label.split()) or "Column"
        name, n = base, 2
        while name.lower() in (x.lower() for x in out):
            name, n = f"{base} ({n})", n + 1
        out.append(name)
    return out


def _shown(c: Cell, fmt: Optional[str]) -> str:
    """About what Excel shows in the cell, to size its column: 23.5 GiB for 23.5 with 0.0 "GiB"."""
    num = _number(c.v)
    if num is None:
        return str(c.v or "")
    units = " ".join(re.findall(r'"([^"]*)"', fmt or ""))
    return f"{num:,.2f}".rstrip("0").rstrip(".") + (f" {units}" if units else "")


def _widths(sheet: Sheet, headers: list[str]) -> list[float]:
    """Wide enough for the header on one line (and its filter button) and for every value, as Excel's AutoFit."""
    out = []
    for i, c in enumerate(sheet.columns):
        if c.width:
            out.append(c.width)
            continue
        values = [_shown(_cell(r[i]), c.format) for r in sheet.rows if i < len(r)]
        longest = max([len(headers[i]) + 3] + [max((len(x) for x in v.split("\n")), default=0) for v in values])
        out.append(min(max(longest * 1.1 + 3, 10), 70))
    return out


def _worksheet(sheet: Sheet, headers: list[str], table_rel: Optional[str], styles: Styles) -> str:
    head = styles.header()
    rows_xml = ['<row r="1" ht="24" customHeight="1">' + "".join(
        f'<c r="{_col(i)}1" s="{head}" t="inlineStr"><is><t xml:space="preserve">{_text(h)}</t></is></c>'
        for i, h in enumerate(headers)) + "</row>"]
    for r, row in enumerate(sheet.rows, 2):
        cells, lines = [], 1
        for i, col in enumerate(sheet.columns):
            c = _cell(row[i]) if i < len(row) else Cell()
            ref = f"{_col(i)}{r}"
            num = _number(c.v)
            if num is not None:
                style = styles.cell(c.s, col.format or NUMBER, col.align, False)
                cells.append(f'<c r="{ref}" s="{style}"><v>{_num(num)}</v></c>')
            elif c.v is None or c.v == "":
                cells.append(f'<c r="{ref}" s="{styles.cell(c.s, None, col.align, False)}"/>')
            else:
                text = str(c.v)
                lines = max(lines, text.count("\n") + 1)
                style = styles.cell(c.s, None, col.align, "\n" in text)
                cells.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{_text(text)}</t></is></c>')
        # roomy rows; a cell with several lines (e.g. two versions during a rollout) gets a line each
        height = 20 if lines == 1 else 15 * lines + 5
        rows_xml.append(f'<row r="{r}" ht="{height}" customHeight="1">{"".join(cells)}</row>')
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w:.1f}" customWidth="1"/>'
                   for i, w in enumerate(_widths(sheet, headers)))
    fx = min(sheet.freeze_cols, len(headers) - 1)
    top_left = f"{_col(fx)}2"
    pane = (f'<pane xSplit="{fx}" ySplit="1" topLeftCell="{top_left}" activePane="bottomRight" state="frozen"/>'
            f'<selection pane="bottomRight" activeCell="{top_left}" sqref="{top_left}"/>' if fx else
            '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/>')
    return (f'{XML}<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_R}">'
            f'<sheetViews><sheetView workbookViewId="0" zoomScale="110" zoomScaleNormal="110">{pane}</sheetView></sheetViews>'
            f'<sheetFormatPr defaultRowHeight="20" customHeight="1"/><cols>{cols}</cols><sheetData>{"".join(rows_xml)}</sheetData>'
            + (f'<tableParts count="1"><tablePart r:id="{table_rel}"/></tableParts>' if table_rel else "")
            + "</worksheet>")


def _table(n: int, sheet: Sheet, headers: list[str]) -> str:
    ref = f"A1:{_col(len(headers) - 1)}{max(len(sheet.rows), 1) + 1}"
    name = f"Table{n}_" + (re.sub(r"[^A-Za-z0-9_]", "_", sheet.name)[:40] or "data")
    cols = "".join(f'<tableColumn id="{i + 1}" name="{_attr(h)}"/>' for i, h in enumerate(headers))
    return (f'{XML}<table xmlns="{NS_MAIN}" id="{n}" name="{name}" displayName="{name}" ref="{ref}" totalsRowShown="0">'
            f'<autoFilter ref="{ref}"/><tableColumns count="{len(headers)}">{cols}</tableColumns>'
            '<tableStyleInfo name="TableStyleLight1" showFirstColumn="0" showLastColumn="0" showRowStripes="0" '
            'showColumnStripes="0"/></table>')


def _str_cache(values: list[str]) -> str:
    return (f'<c:strCache><c:ptCount val="{len(values)}"/>'
            + "".join(f'<c:pt idx="{i}"><c:v>{_text(v)}</c:v></c:pt>' for i, v in enumerate(values)) + "</c:strCache>")


def _chart(chart: Chart, sheet: Sheet, sheet_name: str, headers: list[str]) -> str:
    n = len(sheet.rows)
    last = max(n, 1) + 1
    cats = [str(_cell(r[chart.categories]).v or "") if chart.categories < len(r) else "" for r in sheet.rows]
    series = []
    for k, col in enumerate(chart.series):
        vals = [_number(_cell(r[col]).v) if col < len(r) else None for r in sheet.rows]
        pts = "".join(f'<c:pt idx="{i}"><c:v>{_num(v)}</c:v></c:pt>' for i, v in enumerate(vals) if v is not None)
        series.append(
            f'<c:ser><c:idx val="{k}"/><c:order val="{k}"/>'
            f'<c:tx><c:strRef><c:f>{_text(_ref(sheet_name, col, 1))}</c:f>{_str_cache([headers[col]])}</c:strRef></c:tx>'
            f'<c:spPr><a:solidFill><a:srgbClr val="{chart.colors[k] if k < len(chart.colors) else COLOURS[k % len(COLOURS)]}"/></a:solidFill></c:spPr>'
            '<c:invertIfNegative val="0"/>'
            f'<c:cat><c:strRef><c:f>{_text(_ref(sheet_name, chart.categories, 2, last))}</c:f>{_str_cache(cats)}</c:strRef></c:cat>'
            f'<c:val><c:numRef><c:f>{_text(_ref(sheet_name, col, 2, last))}</c:f>'
            f'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{n}"/>{pts}</c:numCache></c:numRef></c:val>'
            "</c:ser>")
    horizontal = chart.kind == "bar"

    def rich(text: str, size: int) -> str:
        return (f'<c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="{size}" b="1"/></a:pPr>'
                f'<a:r><a:rPr lang="en-US" sz="{size}" b="1"/><a:t>{_text(text)}</a:t></a:r></a:p></c:rich></c:tx>')

    axis_title = (f'<c:title>{rich(chart.axis_title, 1000)}<c:overlay val="0"/></c:title>' if chart.axis_title else "")
    # one series needs no legend: the title says what the bars are
    legend = '<c:legend><c:legendPos val="b"/><c:overlay val="0"/></c:legend>' if len(series) > 1 else ""
    return (
        f'{XML}<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}" xmlns:r="{NS_R}"><c:roundedCorners val="0"/>'
        f'<c:chart><c:title>{rich(chart.title, 1400)}<c:overlay val="0"/></c:title><c:autoTitleDeleted val="0"/>'
        '<c:plotArea><c:layout/>'
        f'<c:barChart><c:barDir val="{"bar" if horizontal else "col"}"/>'
        f'<c:grouping val="{"stacked" if chart.stacked else "clustered"}"/><c:varyColors val="0"/>'
        + "".join(series)
        + f'<c:gapWidth val="{60 if chart.stacked else 80}"/>'
        + ('<c:overlap val="100"/>' if chart.stacked else "")
        + '<c:axId val="500000001"/><c:axId val="500000002"/></c:barChart>'
        # categories top to bottom in the table's order (a horizontal bar chart lists them bottom-up otherwise)
        f'<c:catAx><c:axId val="500000001"/><c:scaling><c:orientation val="{"maxMin" if horizontal else "minMax"}"/></c:scaling>'
        f'<c:delete val="0"/><c:axPos val="{"l" if horizontal else "b"}"/><c:numFmt formatCode="General" sourceLinked="0"/>'
        '<c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>'
        '<c:crossAx val="500000002"/><c:crosses val="autoZero"/><c:auto val="1"/><c:lblAlgn val="ctr"/>'
        '<c:lblOffset val="100"/><c:noMultiLvlLbl val="0"/></c:catAx>'
        '<c:valAx><c:axId val="500000002"/><c:scaling><c:orientation val="minMax"/>'
        + (f'<c:max val="{_num(chart.max)}"/>' if chart.max is not None else "")
        + '<c:min val="0"/></c:scaling>'
        f'<c:delete val="0"/><c:axPos val="{"b" if horizontal else "l"}"/><c:majorGridlines>{LIGHT_LINE}</c:majorGridlines>{axis_title}'
        '<c:numFmt formatCode="General" sourceLinked="0"/><c:majorTickMark val="none"/><c:minorTickMark val="none"/>'
        '<c:tickLblPos val="nextTo"/><c:crossAx val="500000001"/>'
        f'<c:crosses val="{"max" if horizontal else "autoZero"}"/><c:crossBetween val="between"/></c:valAx>'
        '</c:plotArea>'
        + legend
        + '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>'
        '<c:spPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:ln><a:noFill/></a:ln></c:spPr></c:chartSpace>'
    )


def _anchor(i: int, top: int, bottom: int) -> str:
    return (
        f'<xdr:twoCellAnchor editAs="oneCell"><xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{top}</xdr:row>'
        f'<xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>14</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{bottom}</xdr:row>'
        '<xdr:rowOff>0</xdr:rowOff></xdr:to><xdr:graphicFrame macro="">'
        f'<xdr:nvGraphicFramePr><xdr:cNvPr id="{i + 2}" name="Chart {i + 1}"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr>'
        '<xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm><a:graphic>'
        f'<a:graphicData uri="{NS_C}"><c:chart xmlns:c="{NS_C}" xmlns:r="{NS_R}" r:id="rId{i + 1}"/></a:graphicData>'
        '</a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>')


def _charts_worksheet(title: str, styles: Styles) -> str:
    return (f'{XML}<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_R}"><sheetViews><sheetView workbookViewId="0" '
            'showGridLines="0"/></sheetViews><sheetFormatPr defaultRowHeight="15"/><sheetData>'
            f'<row r="1"><c r="A1" s="{styles.title()}" t="inlineStr"><is><t>{_text(title)}</t></is></c></row>'
            '</sheetData><drawing r:id="rId1"/></worksheet>')


def render(book: Workbook) -> bytes:
    """The workbook as .xlsx bytes. Charts go on one sheet, after the data sheets, one under the other."""
    names = [_sheet_name(s.name) for s in book.sheets]
    by_name = {n.lower(): i for i, n in enumerate(names)}
    headers = [_headers(s) for s in book.sheets]
    charts = []
    for ch in book.charts:
        i = by_name.get(_sheet_name(ch.sheet).lower())
        if i is None:
            raise ValueError(f"chart {ch.title!r}: no sheet named {ch.sheet!r}")
        width = len(headers[i])
        if ch.categories >= width or any(c >= width for c in ch.series):
            raise ValueError(f"chart {ch.title!r}: a column is outside its sheet")
        charts.append((ch, i))
    chart_sheet = _sheet_name(book.charts_sheet)
    if charts and chart_sheet.lower() in by_name:
        chart_sheet = _sheet_name(f"{chart_sheet} (charts)")
    all_names = names + ([chart_sheet] if charts else [])

    files: dict[str, str] = {}
    styles = Styles()
    overrides = ['<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
                 '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    for i, s in enumerate(book.sheets):
        n = i + 1
        files[f"xl/worksheets/sheet{n}.xml"] = _worksheet(s, headers[i], "rId1", styles)
        files[f"xl/worksheets/_rels/sheet{n}.xml.rels"] = (
            f'{XML}<Relationships xmlns="{NS_PKG}"><Relationship Id="rId1" Type="{REL}table" Target="../tables/table{n}.xml"/></Relationships>')
        files[f"xl/tables/table{n}.xml"] = _table(n, s, headers[i])
        overrides.append(f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
        overrides.append(f'<Override PartName="/xl/tables/table{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.table+xml"/>')
    if charts:
        n = len(book.sheets) + 1
        files[f"xl/worksheets/sheet{n}.xml"] = _charts_worksheet(chart_sheet, styles)
        files[f"xl/worksheets/_rels/sheet{n}.xml.rels"] = (
            f'{XML}<Relationships xmlns="{NS_PKG}"><Relationship Id="rId1" Type="{REL}drawing" Target="../drawings/drawing1.xml"/></Relationships>')
        overrides.append(f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
        anchors, rels, top = [], [], 2
        for k, (ch, i) in enumerate(charts):
            # a horizontal bar chart grows with its labels, so every bar stays readable
            rows = len(book.sheets[i].rows)
            height = max(16, 5 + int(rows * (1.6 if ch.kind == "bar" else 0.4)))
            anchors.append(_anchor(k, top, top + height))
            top += height + 2
            files[f"xl/charts/chart{k + 1}.xml"] = _chart(ch, book.sheets[i], names[i], headers[i])
            rels.append(f'<Relationship Id="rId{k + 1}" Type="{REL}chart" Target="../charts/chart{k + 1}.xml"/>')
            overrides.append(f'<Override PartName="/xl/charts/chart{k + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/>')
        files["xl/drawings/drawing1.xml"] = f'{XML}<xdr:wsDr xmlns:xdr="{NS_XDR}" xmlns:a="{NS_A}">{"".join(anchors)}</xdr:wsDr>'
        files["xl/drawings/_rels/drawing1.xml.rels"] = f'{XML}<Relationships xmlns="{NS_PKG}">{"".join(rels)}</Relationships>'
        overrides.append('<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>')

    files["xl/workbook.xml"] = (
        f'{XML}<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_R}"><bookViews><workbookView activeTab="0"/></bookViews><sheets>'
        + "".join(f'<sheet name="{_attr(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(all_names))
        + "</sheets></workbook>")
    files["xl/_rels/workbook.xml.rels"] = (
        f'{XML}<Relationships xmlns="{NS_PKG}">'
        + "".join(f'<Relationship Id="rId{i + 1}" Type="{REL}worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(all_names)))
        + f'<Relationship Id="rId{len(all_names) + 1}" Type="{REL}styles" Target="styles.xml"/></Relationships>')
    files["xl/styles.xml"] = styles.xml()
    files["_rels/.rels"] = (f'{XML}<Relationships xmlns="{NS_PKG}"><Relationship Id="rId1" Type="{REL}officeDocument" '
                            'Target="xl/workbook.xml"/></Relationships>')
    files["[Content_Types].xml"] = (
        f'{XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>' + "".join(overrides) + "</Types>")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", files.pop("[Content_Types].xml"))
        for path, body in files.items():
            z.writestr(path, body)
    return buffer.getvalue()
