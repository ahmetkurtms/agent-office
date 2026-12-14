import { Check, ChevronDown, ListFilter, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, usePolling } from "../api";
import { ExportButtons, type XlsxBook, type XlsxCell, type XlsxSheet } from "../components/ExportButtons";
import { StatusBadge } from "../components/StatusBadge";
import { usePersistent } from "../hooks";
import { STATUS_LABEL, ver } from "../format";
import type { PodVersionCell, PodVersionColumn, PodVersionMatrix, PodVersionRow } from "../types";
import { vmHref } from "./Overview";

/** The versions shown in a cell: what its pods run, or the service's own version when it has no pods to tell. */
const cellVersions = (c: PodVersionCell): string[] => (c.pod_versions.length ? c.pod_versions : c.version ? [c.version] : []);

function Cell({ cell, col, vm }: { cell: PodVersionCell | undefined; col: PodVersionColumn; vm: string }) {
  if (!cell) return <span className="faint" title={`${col.name} does not run on ${vm}`}>—</span>;
  const versions = cellVersions(cell);
  if (!versions.length) return <span className="faint">–</span>;
  const mixed = versions.length > 1;
  const title = [
    `${col.name} (${cell.kind}) on ${vm}`,
    `${cell.pods} pod${cell.pods === 1 ? "" : "s"}${mixed ? ` on ${versions.length} versions` : ""}`,
    col.usual && versions.some((v) => v !== col.usual) ? `Most VMs run ${ver(col.usual)}` : null,
  ]
    .filter(Boolean)
    .join("\n");
  return (
    <span className={`pv-versions${mixed ? " mixed" : ""}`} title={title}>
      {versions.map((v) => (
        <span key={v} className={`version-tag ${col.usual && v !== col.usual ? "drift" : ""}`}>
          {ver(v)}
        </span>
      ))}
    </span>
  );
}

function Header({ col }: { col: PodVersionColumn }) {
  const title = [
    `${col.name} (${col.kinds.join(", ")})`,
    `Runs on ${col.vms} VM${col.vms === 1 ? "" : "s"}`,
    col.versions.length > 1 ? `Versions: ${col.versions.map(ver).join(", ")}` : null,
    col.usual ? `Most VMs run ${ver(col.usual)}` : null,
  ]
    .filter(Boolean)
    .join("\n");
  return (
    <th className={`mid${col.differs ? " pv-differs" : ""}`} title={title}>
      {col.name}
    </th>
  );
}

function Row({ row, columns }: { row: PodVersionRow; columns: PodVersionColumn[] }) {
  const open = () => (window.location.hash = vmHref(row));
  return (
    <tr onClick={open}>
      <th scope="row" className="pv-vm">
        <a href={vmHref(row)} className="vm-name" onClick={(e) => e.stopPropagation()}>
          {row.name}
        </a>
        <StatusBadge status={row.status} size="sm" title={row.reason ?? undefined} />
      </th>
      {!row.reachable ? (
        <td colSpan={Math.max(columns.length, 1)} className={`text-${row.status}`} title={row.reason ?? ""}>
          {row.reason ?? "Not checked yet"}: its pods' versions are not known
        </td>
      ) : (
        columns.map((c) => (
          <td key={c.name} className="mid">
            <Cell cell={row.cells[c.name]} col={c} vm={row.name} />
          </td>
        ))
      )}
    </tr>
  );
}

/* ---------------------------------------------------------------- picking the services shown */

/** A list of every service of the namespace: click one to show or hide its column. Opens under its button. */
function ServicePicker({ columns, hidden, setHidden }: { columns: PodVersionColumn[]; hidden: string[]; setHidden: (h: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const f = filter.trim().toLowerCase();
  const listed = columns.filter((c) => !f || c.name.toLowerCase().includes(f));
  const shown = columns.filter((c) => !hidden.includes(c.name)).length;
  const toggle = (name: string) => setHidden(hidden.includes(name) ? hidden.filter((h) => h !== name) : [...hidden, name]);
  // All / None act on the services the list shows (after its filter), so "loki" + None hides every loki
  const names = listed.map((c) => c.name);
  const showAll = () => setHidden(hidden.filter((h) => !names.includes(h)));
  const hideAll = () => setHidden([...new Set([...hidden, ...names])]);
  return (
    <div className="picker" ref={box}>
      <button type="button" className={`btn${hidden.length ? " active" : ""}`} aria-expanded={open} aria-haspopup="listbox" onClick={() => setOpen(!open)}>
        <ListFilter size={15} aria-hidden /> Services {shown === columns.length ? "(all)" : `(${shown} of ${columns.length})`}
        <ChevronDown size={14} aria-hidden />
      </button>
      {open && (
        <div className="picker-pop" role="dialog" aria-label="Services to show">
          <div className="picker-head">
            <label className="search">
              <Search size={14} aria-hidden />
              <input className="input" autoFocus type="search" placeholder="Filter services…" value={filter} onChange={(e) => setFilter(e.target.value)} />
            </label>
            <div className="picker-actions">
              <span className="small muted">
                {shown} of {columns.length} shown
              </span>
              <button type="button" className="btn link small" onClick={showAll}>
                Show {f ? "these" : "all"}
              </button>
              <button type="button" className="btn link small" onClick={hideAll}>
                Hide {f ? "these" : "all"}
              </button>
            </div>
          </div>
          <ul className="picker-list" role="listbox" aria-multiselectable="true">
            {listed.map((c) => {
              const on = !hidden.includes(c.name);
              return (
                <li key={c.name} role="option" aria-selected={on}>
                  <button type="button" className={on ? "on" : undefined} onClick={() => toggle(c.name)} title={on ? "Click to hide this column" : "Click to show this column"}>
                    <span className="picker-check" aria-hidden>
                      {on && <Check size={14} />}
                    </span>
                    <span className="picker-name">{c.name}</span>
                    <span className={`picker-hint small${c.differs ? " text-warning" : " faint"}`}>
                      {c.differs ? `${c.versions.length} versions` : c.versions[0] ? ver(c.versions[0]) : ""}
                    </span>
                  </button>
                </li>
              );
            })}
            {!listed.length && <li className="picker-empty small muted">No service matches.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- export */

/** The table as shown, a sheet per service (how many VMs run which version) and a chart of it. */
export function buildBook(m: PodVersionMatrix, rows: PodVersionRow[], cols: PodVersionColumn[]): XlsxBook {
  const table: XlsxSheet = {
    name: "Pod versions",
    columns: [{ label: "VM", align: "left" }, { label: "VM status" }, ...cols.map((c) => ({ label: c.name }))],
    freeze_cols: 1,
    rows: rows.map((r) => [
      r.name,
      { v: STATUS_LABEL[r.status], s: r.status === "healthy" ? "good" : r.status === "unhealthy" ? "bad" : r.status === "warning" ? "drift" : "muted" },
      ...cols.map((c): XlsxCell => {
        if (!r.reachable) return { v: "unknown", s: "muted" };
        const cell = r.cells[c.name];
        if (!cell) return { v: "not running", s: "muted" };
        const vs = cellVersions(cell);
        return { v: vs.map(ver).join("\n"), s: c.usual && vs.some((v) => v !== c.usual) ? "drift" : null };
      }),
    ]),
  };
  const known = rows.filter((r) => r.reachable);
  const summary: XlsxSheet = {
    name: "Services",
    columns: [
      { label: "Service", align: "left" },
      ...["Kind", "Most common version", "VMs on the most common version", "VMs on another version", "VMs without it", "All versions", "Differs"].map((label) => ({ label })),
    ],
    rows: cols.map((c) => {
      const top = c.usual ?? c.versions[0] ?? null;
      const running = known.filter((r) => r.cells[c.name]);
      const onTop = running.filter((r) => {
        const vs = cellVersions(r.cells[c.name]);
        return vs.length === 1 && vs[0] === top;
      }).length;
      return [
        c.name,
        c.kinds.join(", "),
        top ? ver(top) : null,
        onTop,
        { v: running.length - onTop, s: running.length - onTop ? "drift" : null },
        known.length - running.length,
        { v: c.versions.map(ver).join(", "), s: c.differs ? "drift" : null },
        { v: c.differs ? "Yes" : "No", s: c.differs ? "drift" : "good" },
      ];
    }),
  };
  // one line per service and version, with the VMs on it (easy to filter or pivot)
  const spread: XlsxSheet = {
    name: "Versions",
    columns: [{ label: "Service", align: "left" }, { label: "Version" }, { label: "Is the most common" }, { label: "VMs" }, { label: "Which VMs", align: "left" }],
    rows: cols.flatMap((c) => {
      const top = c.usual ?? c.versions[0];
      return c.versions.map((v): XlsxCell[] => {
        const on = known.filter((r) => r.cells[c.name] && cellVersions(r.cells[c.name]).includes(v)).map((r) => r.name);
        // a version most VMs do not run is amber across its line, as on the Pod versions sheet
        const s = v === top ? null : ("drift" as const);
        return [c.name, { v: ver(v), s }, { v: v === top ? "Yes" : "No", s }, { v: on.length, s }, { v: on.join(", "), s }];
      });
    }),
  };
  return {
    sheets: [table, summary, spread],
    charts: cols.length
      ? [{ title: `VMs per ${m.namespace} service, by version`, sheet: "Services", categories: 0, series: [3, 4, 5], stacked: true, axis_title: "VMs", colors: ["16A34A", "E9A516", "D5DAE1"] }]
      : [],
  };
}

/** Every VM (a row) against every service of one namespace (a column): the versions its pods run on that VM. */
export function PodVersionsPage({ defaultNamespace, refreshKey }: { defaultNamespace: string; refreshKey: number }) {
  const [namespace, setNamespace] = usePersistent<string>("podVersionsNamespace", "");
  const [onlyDiff, setOnlyDiff] = usePersistent<boolean>("podVersionsOnlyDiff", false);
  // the services hidden in each namespace, remembered between visits
  const [hiddenBy, setHiddenBy] = usePersistent<Record<string, string[]>>("podVersionsHidden", {});
  const [search, setSearch] = useState("");
  const ns = namespace || defaultNamespace;
  const matrix = usePolling(() => api.podVersions(ns || undefined), 30_000, [ns, refreshKey]);
  const m = matrix.data;
  const q = search.trim().toLowerCase();
  const hidden = (m && hiddenBy[m.namespace]) || [];
  const setHidden = (h: string[]) => m && setHiddenBy({ ...hiddenBy, [m.namespace]: h });

  // a search that names VMs shows those VMs with every service; otherwise it picks services, on every VM
  const { rows, shownColumns } = useMemo(() => {
    if (!m) return { rows: [], shownColumns: [] };
    const cols = m.columns.filter((c) => !hidden.includes(c.name) && (!onlyDiff || c.differs));
    const vmHits = q ? m.rows.filter((r) => r.name.toLowerCase().includes(q)) : [];
    if (vmHits.length) return { rows: vmHits, shownColumns: cols };
    return { rows: m.rows, shownColumns: q ? cols.filter((c) => c.name.toLowerCase().includes(q)) : cols };
  }, [m, hidden, onlyDiff, q]);

  if (matrix.error && !m) return <div className="error-box">Cannot load the pod versions: {matrix.error}</div>;
  if (!m) return <p className="muted pad">Loading…</p>;

  const differing = m.columns.filter((c) => c.differs).length;
  const namespaces = m.namespaces.includes(m.namespace) ? m.namespaces : [m.namespace, ...m.namespaces];
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="section-bar">
        <div className="toolbar">
          <h2 className="section-title">
            Pod versions{" "}
            <span className="count" style={{ minWidth: 0 }}>
              {shownColumns.length === m.columns.length ? m.columns.length : `${shownColumns.length} of ${m.columns.length}`} services ·{" "}
              {rows.length === m.rows.length ? m.rows.length : `${rows.length} of ${m.rows.length}`} VMs
            </span>
          </h2>
          <select className="select" value={m.namespace} onChange={(e) => setNamespace(e.target.value === defaultNamespace ? "" : e.target.value)} aria-label="Namespace">
            {namespaces.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
          {m.columns.length > 0 && <ServicePicker columns={m.columns} hidden={hidden} setHidden={setHidden} />}
          <label className="toggle" title="Show only the services whose version is not the same on every VM">
            <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} />
            Only differences ({differing})
          </label>
        </div>
        <div className="toolbar">
          <label className="search">
            <Search size={14} aria-hidden />
            <input className="input" type="search" placeholder="Search VM or service…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search VMs and services" />
          </label>
          <ExportButtons name={`pod-versions-${m.namespace}`} book={() => buildBook(m, rows, shownColumns)} disabled={!shownColumns.length} />
        </div>
      </div>
      <p className="muted small" style={{ margin: 0 }}>
        One row per VM, one column per {m.namespace} service. A cell lists every version that service's pods run on that VM (more than one
        during a rollout); <span className="version-tag drift">amber</span> is not the version most VMs run. The exports hold what is shown.
      </p>

      {!m.columns.length ? (
        <div className="panel empty-inline">No service runs in {m.namespace} on any VM.</div>
      ) : !shownColumns.length ? (
        <div className="panel empty-inline">
          {q ? "No VM or service matches your search." : onlyDiff ? "Every service shown runs the same version on every VM." : "Every service is hidden: pick some under Services."}
        </div>
      ) : (
        <div className="panel table-wrap pv-wrap" style={{ padding: 0 }}>
          <table className="vm-table pv-table">
            <thead>
              <tr>
                <th className="pv-vm">VM</th>
                {shownColumns.map((c) => (
                  <Header key={c.name} col={c} />
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <Row key={r.key} row={r} columns={shownColumns} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
