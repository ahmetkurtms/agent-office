import { ChevronDown, ChevronUp, ChevronsUpDown, Download, Search } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { api, usePolling } from "../api";
import { MiniMeter } from "../components/Meter";
import { StatusBadge } from "../components/StatusBadge";
import { usePersistent } from "../hooks";
import { age, bytes, cores, mostCommon, timeAgo } from "../format";
import type { HardwareRow, NodeInfo } from "../types";
import { vmHref } from "./Overview";

/** Bytes in GiB with one decimal, so machines of nearly the same size can be told apart (45.2 vs 45.7 GiB). */
const gib = (n: number | null | undefined) => (n == null ? null : `${(n / 2 ** 30).toFixed(1)} GiB`);
const coreCount = (m: number | null | undefined) => (m == null ? null : `${+(m / 1000).toFixed(2)}`);
const pct = (used: number | null | undefined, of: number | null | undefined) =>
  used == null || !of ? null : Math.round((100 * used) / of * 10) / 10;
/** A long ID cut to its start; the whole one is in the tooltip. */
const shortId = (id: string | null | undefined) => (id ? (id.length > 13 ? `${id.slice(0, 12)}…` : id) : null);
const nonZero = (r: Record<string, string> | undefined) =>
  Object.entries(r ?? {}).filter(([, v]) => v && v !== "0").map(([k, v]) => `${k}: ${v}`).join(", ") || null;

type Group = "Machine" | "CPU" | "Memory" | "Disk" | "Pods" | "System" | "Kubernetes" | "Identity";
const GROUPS: Group[] = ["Machine", "CPU", "Memory", "Disk", "Pods", "System", "Kubernetes", "Identity"];

interface Col {
  id: string;
  group: Group;
  label: string;
  /** The value as text: what is searched, compared across VMs, sorted on (unless `sort`) and exported. */
  text: (r: HardwareRow, n: NodeInfo) => string | null;
  sort?: (r: HardwareRow, n: NodeInfo) => number | null;
  render?: (r: HardwareRow, n: NodeInfo) => ReactNode;
  title?: (r: HardwareRow, n: NodeInfo) => string | undefined;
  /** A spec every VM should share: amber when this VM's differs from what most VMs have. */
  spec?: boolean;
  num?: boolean;
}

const COLS: Col[] = [
  { id: "node", group: "Machine", label: "Node", text: (_, n) => n.name },
  { id: "roles", group: "Machine", label: "Roles", text: (_, n) => n.roles.join(", ") || null },
  { id: "instance", group: "Machine", label: "Instance type", text: (_, n) => n.instance_type ?? null, spec: true },
  { id: "region", group: "Machine", label: "Region", text: (_, n) => n.region ?? null },
  { id: "zone", group: "Machine", label: "Zone", text: (_, n) => n.zone ?? null },
  { id: "ip", group: "Machine", label: "Internal IP", text: (_, n) => n.internal_ip },
  { id: "extip", group: "Machine", label: "External IP", text: (_, n) => n.external_ip ?? null },
  { id: "host", group: "Machine", label: "Hostname", text: (_, n) => n.hostname ?? null },

  { id: "cpu-total", group: "CPU", label: "Cores", num: true, spec: true, text: (_, n) => coreCount(n.cpu_total_millicores), sort: (_, n) => n.cpu_total_millicores ?? null },
  { id: "cpu-alloc", group: "CPU", label: "Allocatable", num: true, text: (_, n) => coreCount(n.cpu_capacity_millicores), sort: (_, n) => n.cpu_capacity_millicores, title: () => "Cores pods may use (capacity minus what the system keeps)" },
  { id: "cpu-used", group: "CPU", label: "In use", num: true, text: (_, n) => cores(n.cpu_usage_millicores), sort: (_, n) => n.cpu_usage_millicores },
  {
    id: "cpu-pct", group: "CPU", label: "Usage", num: true,
    text: (r, n) => (r.metrics_available && n.cpu_percent != null ? `${n.cpu_percent}%` : null), sort: (_, n) => n.cpu_percent,
    render: (r, n) => (r.metrics_available ? <MiniMeter label="CPU" percent={n.cpu_percent} /> : <Missing why="metrics-server not installed" />),
  },

  { id: "mem-total", group: "Memory", label: "Total", num: true, spec: true, text: (_, n) => gib(n.memory_total_bytes), sort: (_, n) => n.memory_total_bytes ?? null },
  { id: "mem-alloc", group: "Memory", label: "Allocatable", num: true, text: (_, n) => gib(n.memory_capacity_bytes), sort: (_, n) => n.memory_capacity_bytes, title: () => "Memory pods may use" },
  { id: "mem-used", group: "Memory", label: "In use", num: true, text: (_, n) => (n.memory_usage_bytes == null ? null : bytes(n.memory_usage_bytes)), sort: (_, n) => n.memory_usage_bytes },
  {
    id: "mem-pct", group: "Memory", label: "Usage", num: true,
    text: (r, n) => (r.metrics_available && n.memory_percent != null ? `${n.memory_percent}%` : null), sort: (_, n) => n.memory_percent,
    render: (r, n) => (r.metrics_available ? <MiniMeter label="Memory" percent={n.memory_percent} /> : <Missing why="metrics-server not installed" />),
  },
  { id: "hugepages", group: "Memory", label: "Hugepages", text: (_, n) => nonZero(n.hugepages) },

  { id: "disk-total", group: "Disk", label: "Ephemeral storage", num: true, spec: true, text: (_, n) => gib(n.disk_capacity_bytes), sort: (_, n) => n.disk_capacity_bytes ?? null, title: () => "The kubelet's disk (ephemeral-storage capacity)" },
  { id: "disk-alloc", group: "Disk", label: "Allocatable", num: true, text: (_, n) => gib(n.disk_allocatable_bytes), sort: (_, n) => n.disk_allocatable_bytes ?? null },

  { id: "pods", group: "Pods", label: "Running", num: true, text: (r) => String(r.pods), sort: (r) => r.pods },
  { id: "pods-cap", group: "Pods", label: "Capacity", num: true, spec: true, text: (_, n) => (n.pods_capacity == null ? null : String(n.pods_capacity)), sort: (_, n) => n.pods_capacity ?? null },
  {
    id: "pods-pct", group: "Pods", label: "Used", num: true,
    text: (r, n) => { const p = pct(r.pods, n.pods_capacity); return p == null ? null : `${p}%`; },
    sort: (r, n) => pct(r.pods, n.pods_capacity),
    render: (r, n) => { const p = pct(r.pods, n.pods_capacity); return p == null ? <Missing /> : <MiniMeter label="Pods" percent={p} />; },
  },
  { id: "gpus", group: "Pods", label: "GPUs", text: (_, n) => nonZero(n.gpus) },

  { id: "arch", group: "System", label: "Architecture", spec: true, text: (_, n) => n.architecture ?? null },
  { id: "os", group: "System", label: "OS", spec: true, text: (_, n) => n.operating_system ?? null },
  { id: "image", group: "System", label: "OS image", spec: true, text: (_, n) => n.os_image },
  { id: "kernel", group: "System", label: "Kernel", spec: true, text: (_, n) => n.kernel_version ?? null },
  { id: "runtime", group: "System", label: "Container runtime", spec: true, text: (_, n) => n.container_runtime ?? null },

  { id: "kubelet", group: "Kubernetes", label: "Kubelet", spec: true, text: (_, n) => n.kubelet_version },
  { id: "server", group: "Kubernetes", label: "API server", spec: true, text: (r) => r.server_version },
  { id: "latency", group: "Kubernetes", label: "API latency", num: true, text: (r) => (r.latency_ms == null ? null : `${r.latency_ms} ms`), sort: (r) => r.latency_ms },
  {
    id: "created", group: "Kubernetes", label: "Node age", num: true,
    text: (r, n) => (n.created_at ? age(n.created_at, r.checked_at) : null), sort: (_, n) => (n.created_at ? -Date.parse(n.created_at) : null),
    title: (_, n) => (n.created_at ? `Joined the cluster ${new Date(n.created_at).toLocaleString()}` : undefined),
  },
  { id: "sched", group: "Kubernetes", label: "Schedulable", text: (_, n) => (n.unschedulable ? "Cordoned" : "Yes") },
  { id: "taints", group: "Kubernetes", label: "Taints", text: (_, n) => (n.taints ?? []).join(", ") || null },
  {
    id: "conditions", group: "Kubernetes", label: "Conditions",
    text: (_, n) => n.conditions.filter((c) => !c.ok).map((c) => c.type).join(", ") || "All OK",
    render: (_, n) => {
      const bad = n.conditions.filter((c) => !c.ok);
      return bad.length ? <span className="text-unhealthy">{bad.map((c) => c.type).join(", ")}</span> : <span className="text-healthy">All OK</span>;
    },
    title: (_, n) => n.conditions.map((c) => `${c.type}: ${c.status}${c.reason ? ` (${c.reason})` : ""}`).join("\n"),
  },

  { id: "machine", group: "Identity", label: "Machine ID", text: (_, n) => n.machine_id ?? null, render: (_, n) => shortId(n.machine_id) ?? <Missing />, title: (_, n) => n.machine_id ?? undefined },
  { id: "uuid", group: "Identity", label: "System UUID", text: (_, n) => n.system_uuid ?? null, render: (_, n) => shortId(n.system_uuid) ?? <Missing />, title: (_, n) => n.system_uuid ?? undefined },
  { id: "boot", group: "Identity", label: "Boot ID", text: (_, n) => n.boot_id ?? null, render: (_, n) => shortId(n.boot_id) ?? <Missing />, title: (_, n) => (n.boot_id ? `${n.boot_id}\nChanges each time the machine restarts` : undefined) },
];

function Missing({ why }: { why?: string }) {
  return <span className="faint" title={why}>—</span>;
}

type Dir = "asc" | "desc";

function exportCsv(rows: HardwareRow[], cols: Col[]) {
  const esc = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
  const head = ["VM", "Status", ...cols.map((c) => `${c.group} ${c.label}`)];
  const lines = rows.map((r) => [r.name, r.status, ...cols.map((c) => (r.node_info ? c.text(r, r.node_info) ?? "" : ""))]);
  const csv = [head, ...lines].map((l) => l.map(esc).join(",")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  a.download = `vm-hardware-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** Every VM (a row) and its machine (the columns, in groups): CPU, memory, disk, pod capacity, OS, IDs. */
export function HardwarePage({ refreshKey }: { refreshKey: number }) {
  const hw = usePolling(api.hardware, 30_000, [refreshKey]);
  const [hidden, setHidden] = usePersistent<Group[]>("hardwareHiddenGroups", []);
  const [onlyDiff, setOnlyDiff] = usePersistent<boolean>("hardwareOnlyDiff", false);
  const [sort, setSort] = useState<string | null>(null);
  const [dir, setDir] = useState<Dir>("asc");
  const [search, setSearch] = useState("");
  const data = hw.data;
  const q = search.trim().toLowerCase();

  const known = useMemo(() => (data ?? []).filter((r) => r.node_info), [data]);
  // what most VMs have, for each spec column; a VM with another value shows it in amber
  const usual = useMemo(() => {
    const out: Record<string, string | null> = {};
    for (const c of COLS) if (c.spec) out[c.id] = known.length >= 2 ? mostCommon(known.map((r) => c.text(r, r.node_info!))) : null;
    return out;
  }, [known]);
  // columns: of the groups shown, those some VM reports; with Only differences, those where the VMs differ
  const cols = useMemo(
    () =>
      COLS.filter((c) => {
        if (hidden.includes(c.group)) return false;
        const values = known.map((r) => c.text(r, r.node_info!));
        if (!values.some((v) => v != null)) return false;
        return !onlyDiff || new Set(values).size > 1;
      }),
    [known, hidden, onlyDiff],
  );
  const rows = useMemo(() => {
    let out = (data ?? []).filter(
      (r) => !q || r.name.toLowerCase().includes(q) || (r.node_info && COLS.some((c) => c.text(r, r.node_info!)?.toLowerCase().includes(q))),
    );
    const col = COLS.find((c) => c.id === sort);
    if (col) {
      const key = (r: HardwareRow) => (r.node_info ? (col.sort ? col.sort(r, r.node_info) : col.text(r, r.node_info)) : null);
      out = [...out].sort((a, b) => {
        const x = key(a), y = key(b);
        if (x == null || y == null) return x == null && y == null ? 0 : x == null ? 1 : -1; // unknown last, either way
        const d = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
        return dir === "asc" ? d : -d;
      });
    }
    return out;
  }, [data, q, sort, dir]);

  if (hw.error && !data) return <div className="error-box">Cannot load the hardware: {hw.error}</div>;
  if (!data) return <p className="muted pad">Loading…</p>;

  const onSort = (id: string) => {
    if (sort === id) setDir(dir === "asc" ? "desc" : "asc");
    else {
      setSort(id);
      setDir("asc");
    }
  };
  const toggleGroup = (g: Group) => setHidden(hidden.includes(g) ? hidden.filter((x) => x !== g) : [...hidden, g]);
  const groupSpans = GROUPS.map((g) => ({ g, n: cols.filter((c) => c.group === g).length })).filter((x) => x.n);
  const differing = Object.entries(usual).filter(([id, u]) => u && known.some((r) => COLS.find((c) => c.id === id)!.text(r, r.node_info!) !== u)).length;

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="section-bar">
        <div className="toolbar">
          <h2 className="section-title">
            Hardware <span className="count" style={{ minWidth: 0 }}>{rows.length === data.length ? data.length : `${rows.length} of ${data.length}`} VMs</span>
          </h2>
          <label className="toggle" title="Show only the columns where the VMs do not all have the same value">
            <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} />
            Only differences
          </label>
          {differing > 0 && (
            <span className="small text-warning" title="Specs (instance type, cores, memory, disk, OS, kernel, runtime, Kubernetes) where some VM is not like most">
              {differing} spec{differing === 1 ? "" : "s"} differ between VMs
            </span>
          )}
        </div>
        <div className="toolbar">
          <label className="search">
            <Search size={14} aria-hidden />
            <input className="input" type="search" placeholder="Search VM, IP, kernel…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search VMs" />
          </label>
          <button type="button" className="btn" onClick={() => exportCsv(rows, cols)} title="Download the rows and columns shown as a CSV file (Excel)">
            <Download size={15} aria-hidden /> CSV
          </button>
        </div>
      </div>
      <div className="toolbar hw-groups" role="group" aria-label="Column groups to show">
        <span className="small muted">Show:</span>
        {GROUPS.map((g) => (
          <label key={g} className="toggle small">
            <input type="checkbox" checked={!hidden.includes(g)} onChange={() => toggleGroup(g)} />
            {g}
          </label>
        ))}
        <span className="small muted" style={{ marginLeft: "auto" }}>
          <span className="version-tag drift">Amber</span>: not what most VMs have. Hover a cell for more.
        </span>
      </div>

      {!cols.length ? (
        <div className="panel empty-inline">{onlyDiff ? "Every VM has the same values in the columns shown." : "Pick a group of columns to show."}</div>
      ) : (
        <div className="panel table-wrap pv-wrap" style={{ padding: 0 }}>
          <table className="vm-table pv-table hw-table">
            <thead>
              <tr className="hw-group-row">
                <th className="pv-vm" rowSpan={2}>
                  VM
                </th>
                {groupSpans.map(({ g, n }) => (
                  <th key={g} colSpan={n} className="mid hw-group">
                    {g}
                  </th>
                ))}
              </tr>
              <tr>
                {cols.map((c, i) => {
                  const active = sort === c.id;
                  const Icon = !active ? ChevronsUpDown : dir === "asc" ? ChevronUp : ChevronDown;
                  const first = i === 0 || cols[i - 1].group !== c.group;
                  return (
                    <th key={c.id} className={`mid${first ? " hw-first" : ""}`} aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}>
                      <button type="button" onClick={() => onSort(c.id)}>
                        {c.label}
                        <Icon size={13} className="sort-icon" aria-hidden />
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const n = r.node_info;
                return (
                  <tr key={r.key} onClick={() => (window.location.hash = vmHref(r))}>
                    <th scope="row" className="pv-vm">
                      <a href={vmHref(r)} className="vm-name" onClick={(e) => e.stopPropagation()}>
                        {r.name}
                      </a>
                      <StatusBadge status={r.status} size="sm" title={r.reason ?? undefined} />
                    </th>
                    {!n ? (
                      <td colSpan={cols.length} className={`text-${r.status}`} title={r.reason ?? ""}>
                        {r.reason ?? "Not checked yet"}: its hardware is not known{r.checked_at ? ` (checked ${timeAgo(r.checked_at)})` : ""}
                      </td>
                    ) : (
                      cols.map((c, i) => {
                        const text = c.text(r, n);
                        const odd = c.spec && usual[c.id] && text !== usual[c.id];
                        const first = i === 0 || cols[i - 1].group !== c.group;
                        const tip = [c.title?.(r, n), odd ? `Most VMs: ${usual[c.id]}` : null].filter(Boolean).join("\n") || undefined;
                        return (
                          <td key={c.id} className={`mid${c.num ? " tabular" : ""}${first ? " hw-first" : ""}`} title={tip}>
                            {c.render ? (
                              c.render(r, n)
                            ) : text == null ? (
                              <Missing />
                            ) : (
                              <span className={odd ? "version-tag drift" : undefined}>{text}</span>
                            )}
                          </td>
                        );
                      })
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
