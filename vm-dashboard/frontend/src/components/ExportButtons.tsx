import { FileSpreadsheet, FileText, Loader2 } from "lucide-react";
import { useState } from "react";

/* ---------------------------------------------------------------- what an export holds */

/** amber: not what most VMs have; bad / good: red / green; muted: grey (not running, unknown). */
export type Tone = "drift" | "bad" | "good" | "muted";
export type XlsxValue = string | number | null;
export type XlsxCell = XlsxValue | { v: XlsxValue; s?: Tone | null };

export interface XlsxSheet {
  name: string;
  // format: an Excel number format for its numbers, e.g. 0.0 "GiB" (the cell reads 23.5 GiB yet stays a number)
  columns: { label: string; width?: number; format?: string; align?: "left" | "center" | "right" }[];
  rows: XlsxCell[][];
  freeze_cols?: number; // the first columns stay in view when scrolling sideways (default 1)
}

/** A native Excel bar chart over columns of a sheet: `categories` holds the labels, each of `series` a bar colour. */
export interface XlsxChart {
  title: string;
  sheet: string;
  categories?: number;
  series: number[];
  kind?: "bar" | "column";
  stacked?: boolean;
  max?: number;
  axis_title?: string;
  colors?: string[]; // hex RGB per series, e.g. "16A34A"
}

export interface XlsxBook {
  sheets: XlsxSheet[];
  charts?: XlsxChart[];
}

const value = (c: XlsxCell): XlsxValue => (c !== null && typeof c === "object" ? c.v : c);
const today = () => new Date().toISOString().slice(0, 10);

function save(blob: Blob, filename: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/** The first sheet as CSV (Excel opens it; the UTF-8 mark keeps names like "Zürich" intact). */
export function downloadCsv(name: string, sheet: XlsxSheet) {
  const esc = (v: XlsxValue) => {
    const s = v == null ? "" : String(v);
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  // a CSV has no number formats: the unit goes in the header instead ("Memory Total (GiB)")
  const unit = (format?: string) => [...(format ?? "").matchAll(/"([^"]*)"/g)].map((m) => m[1].trim()).join(" ");
  const header = sheet.columns.map((c) => (unit(c.format) && !c.label.includes(`(${unit(c.format)})`) ? `${c.label} (${unit(c.format)})` : c.label));
  const lines = [header.map(esc), ...sheet.rows.map((r) => r.map((c) => esc(value(c))))];
  save(new Blob(["﻿" + lines.map((l) => l.join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" }), `${name}-${today()}.csv`);
}

/** The whole book as .xlsx: built by the backend (Excel tables, highlighted cells, charts). */
export async function downloadXlsx(name: string, book: XlsxBook) {
  const filename = `${name}-${today()}.xlsx`;
  const res = await fetch(`/api/export/xlsx?filename=${encodeURIComponent(filename)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(book),
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  save(await res.blob(), filename);
}

/* ---------------------------------------------------------------- the buttons */

/** CSV (the table as shown) and Excel (the table, summaries and charts). `book` is built when a button is pressed. */
export function ExportButtons({ name, book, disabled }: { name: string; book: () => XlsxBook; disabled?: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function excel() {
    setBusy(true);
    setError(null);
    try {
      await downloadXlsx(name, book());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <span className="export-buttons">
      <button type="button" className="btn" disabled={disabled} onClick={() => downloadCsv(name, book().sheets[0])} title="Download the table as shown, as a CSV file">
        <FileText size={15} aria-hidden /> CSV
      </button>
      <button
        type="button"
        className="btn"
        disabled={disabled || busy}
        onClick={excel}
        title="Download an Excel file: the table as shown (with filters and highlights), a summary and charts"
      >
        {busy ? <Loader2 size={15} className="spin" aria-hidden /> : <FileSpreadsheet size={15} aria-hidden />} Excel + charts
      </button>
      {error && (
        <span className="small text-unhealthy" role="alert" title={error}>
          Export failed
        </span>
      )}
    </span>
  );
}
