import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { api, usePolling } from "../api";
import { StatusBadge } from "../components/StatusBadge";
import { usePersistent } from "../hooks";
import { ver } from "../format";
import type { PodVersionCell, PodVersionColumn, PodVersionRow } from "../types";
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

/** Every VM (a row) against every service of one namespace (a column): the versions its pods run on that VM. */
export function PodVersionsPage({ defaultNamespace, refreshKey }: { defaultNamespace: string; refreshKey: number }) {
  const [namespace, setNamespace] = usePersistent<string>("podVersionsNamespace", "");
  const [onlyDiff, setOnlyDiff] = usePersistent<boolean>("podVersionsOnlyDiff", false);
  const [search, setSearch] = useState("");
  const ns = namespace || defaultNamespace;
  const matrix = usePolling(() => api.podVersions(ns || undefined), 30_000, [ns, refreshKey]);
  const m = matrix.data;
  const q = search.trim().toLowerCase();

  // a search that names VMs shows those VMs with every service; otherwise it picks services, on every VM
  const { rows, shownColumns } = useMemo(() => {
    if (!m) return { rows: [], shownColumns: [] };
    const cols = m.columns.filter((c) => !onlyDiff || c.differs);
    const vmHits = q ? m.rows.filter((r) => r.name.toLowerCase().includes(q)) : [];
    if (vmHits.length) return { rows: vmHits, shownColumns: cols };
    return { rows: m.rows, shownColumns: q ? cols.filter((c) => c.name.toLowerCase().includes(q)) : cols };
  }, [m, onlyDiff, q]);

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
        </div>
      </div>
      <p className="muted small" style={{ margin: 0 }}>
        One row per VM, one column per {m.namespace} service. A cell lists every version that service's pods run on that VM (more than one
        during a rollout); <span className="version-tag drift">amber</span> is not the version most VMs run.
      </p>

      {!m.columns.length ? (
        <div className="panel empty-inline">No service runs in {m.namespace} on any VM.</div>
      ) : !shownColumns.length ? (
        <div className="panel empty-inline">{onlyDiff && !q ? "Every service runs the same version on every VM." : "No VM or service matches your search."}</div>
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
