import { ChevronDown, ChevronsUpDown, ChevronUp, Search, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { usePersistent } from "../hooks";
import { age, SEVERITY } from "../format";
import type { DeleteVolumesResult, VolumeDeleteResult, VolumeInfo } from "../types";
import { ExportButtons, type XlsxBook, type XlsxCell } from "./ExportButtons";
import { StatusBadge } from "./StatusBadge";

const RELEASED = "Released";
type SortKey = "name" | "class" | "capacity" | "claim" | "age" | "status" | "reclaim" | "node";
type SortDir = "asc" | "desc";
const SORT_KEYS: SortKey[] = ["name", "class", "capacity", "claim", "age", "status", "reclaim", "node"];

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const claimOf = (v: VolumeInfo) => (v.claim_name ? `${v.claim_namespace ? `${v.claim_namespace}/` : ""}${v.claim_name}` : "");

/** What the phase means, for its tooltip. */
const PHASE_NOTE: Record<string, string> = {
  Bound: "In use: bound to its claim.",
  Available: "Free: no claim is bound to it yet.",
  Released: "Its claim was deleted, but its reclaim policy kept the volume. No new claim can use it; it stays until it is deleted.",
  Failed: "Kubernetes could not reclaim it (clean it up) after its claim was deleted.",
  Pending: "Not ready to be used yet.",
};

function matches(v: VolumeInfo, q: string): boolean {
  return [v.name, v.storage_class, v.capacity, claimOf(v), v.phase, v.reclaim_policy, v.node, v.path, ...v.used_by].some(
    (x) => (x ?? "").toLowerCase().includes(q),
  );
}

function compare(a: VolumeInfo, b: VolumeInfo, key: SortKey): number {
  const text = (x: string | null | undefined, y: string | null | undefined) => (x ?? "").localeCompare(y ?? "");
  switch (key) {
    case "class":
      return text(a.storage_class, b.storage_class);
    case "capacity":
      return (a.capacity_bytes ?? -1) - (b.capacity_bytes ?? -1);
    case "claim":
      return text(claimOf(a), claimOf(b));
    case "age": // oldest first when ascending, as OpenLens
      return Date.parse(b.created_at ?? "") - Date.parse(a.created_at ?? "") || 0;
    case "status":
      return SEVERITY[a.status] - SEVERITY[b.status] || text(a.phase, b.phase);
    case "reclaim":
      return text(a.reclaim_policy, b.reclaim_policy);
    case "node":
      return text(a.node, b.node);
    default:
      return 0;
  }
}

/** What a delete did, in one or two sentences: what was deleted, then what was not and why. */
function summary(r: DeleteVolumesResult): { tone: "ok" | "note" | "error"; text: string } {
  const notDone = r.results.filter((x) => x.outcome !== "deleted" && x.outcome !== "gone");
  const parts: string[] = [];
  if (r.deleted > 0)
    parts.push(
      r.demo
        ? `Deleted ${plural(r.deleted, "volume")} (demo data: nothing was really deleted, they are hidden until the app restarts).`
        : `Deleted ${plural(r.deleted, "volume")}.`,
    );
  const byReason = new Map<string, VolumeDeleteResult[]>();
  for (const x of notDone) byReason.set(x.detail ?? x.outcome, [...(byReason.get(x.detail ?? x.outcome) ?? []), x]);
  for (const [why, list] of byReason) {
    const names = list.length <= 3 ? `: ${list.map((x) => x.name).join(", ")}` : "";
    parts.push(`${plural(list.length, "volume")} not deleted, ${why}${names}.`);
  }
  return { tone: !notDone.length ? "ok" : r.deleted ? "note" : "error", text: parts.join(" ") };
}

interface Props {
  vmName: string;
  volumes: VolumeInfo[];
  checkedAt: string | null;
  sharedCluster: boolean; // other VMs are nodes of the same cluster: show each volume's node
  canDelete: boolean;
  onDelete: (names: string[]) => Promise<DeleteVolumesResult>;
}

/** The VM's PersistentVolumes, as OpenLens' Storage > Persistent Volumes lists them; Released ones can be deleted. */
export function VolumeList({ vmName, volumes, checkedAt, sharedCluster, canDelete, onDelete }: Props) {
  const [search, setSearch] = useState("");
  const [onlyReleased, setOnlyReleased] = useState(false);
  const [storedSort, setSort] = usePersistent<SortKey>("pvSort", "status");
  const sort = SORT_KEYS.includes(storedSort) ? storedSort : "status";
  const [storedDir, setDir] = usePersistent<SortDir>("pvSortDir", "desc");
  const dir = storedDir === "asc" ? "asc" : "desc";
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "note" | "error"; text: string } | null>(null);

  const released = volumes.filter((v) => v.phase === RELEASED);
  // a ticked volume that is gone, or no longer Released, is unticked
  useEffect(() => {
    const now = new Set(released.map((v) => v.name));
    setPicked((p) => (([...p].every((n) => now.has(n)) ? p : new Set([...p].filter((n) => now.has(n))))));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [volumes]);
  useEffect(() => {
    if (!released.length) setOnlyReleased(false);
  }, [released.length]);

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = volumes.filter((v) => (!onlyReleased || v.phase === RELEASED) && (!q || matches(v, q)));
    const sign = dir === "asc" ? 1 : -1;
    return list.sort((a, b) => sign * compare(a, b, sort) || a.name.localeCompare(b.name));
  }, [volumes, search, onlyReleased, sort, dir]);

  const onSort = (k: SortKey) => {
    if (k === sort) setDir(dir === "asc" ? "desc" : "asc");
    else {
      setSort(k);
      setDir(k === "status" || k === "capacity" ? "desc" : "asc");
    }
  };
  const shownReleased = shown.filter((v) => v.phase === RELEASED);
  /** "Only Released" also ticks them all (those the search matches), ready for Delete; unticking it unticks them. */
  function showOnlyReleased(on: boolean) {
    setOnlyReleased(on);
    if (!canDelete) return;
    const q = search.trim().toLowerCase();
    setPicked(on ? new Set(released.filter((v) => !q || matches(v, q)).map((v) => v.name)) : new Set());
  }
  const allPicked = shownReleased.length > 0 && shownReleased.every((v) => picked.has(v.name));
  const toggle = (name: string) =>
    setPicked((p) => {
      const next = new Set(p);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });

  async function remove() {
    const chosen = released.filter((v) => picked.has(v.name));
    if (!chosen.length) return;
    const list = chosen
      .slice(0, 12)
      .map((v) => `  ${v.name}  (${[v.capacity, v.claim_name && `was ${claimOf(v)}`].filter(Boolean).join(", ")})`)
      .join("\n");
    const more = chosen.length > 12 ? `\n  … and ${chosen.length - 12} more` : "";
    const kept = chosen.filter((v) => v.reclaim_policy !== "Delete");
    const data = kept.length
      ? `\n\nOnly the PersistentVolume is deleted. Its data stays where it is${kept.some((v) => v.path) ? " (the folder on the VM's disk shown under its name)" : ""}: remove it by hand to free the space.`
      : "";
    const msg = `Are you sure you want to delete ${plural(chosen.length, "Released volume")} on ${vmName}?\n\n${list}${more}${data}`;
    if (!window.confirm(msg)) return;
    setBusy(true);
    setNote(null);
    try {
      const r = await onDelete(chosen.map((v) => v.name));
      setNote(summary(r));
      setPicked(new Set());
    } catch (e) {
      setNote({ tone: "error", text: `Could not delete the volumes: ${e instanceof Error ? e.message : String(e)}` });
    } finally {
      setBusy(false);
    }
  }

  const book = (): XlsxBook => ({
    sheets: [
      {
        name: "Persistent Volumes",
        columns: [
          { label: "Name", width: 46 },
          { label: "Storage Class", width: 18 },
          { label: "Capacity", width: 11, align: "right" },
          { label: "Claim", width: 46 },
          { label: "Status", width: 11, align: "center" },
          { label: "Reclaim policy", width: 15, align: "center" },
          { label: "Access modes", width: 17 },
          ...(sharedCluster ? [{ label: "Node", width: 28 }] : []),
          { label: "Path", width: 60 },
          { label: "Used by", width: 40 },
          { label: "Created", width: 20 },
        ],
        rows: shown.map((v): XlsxCell[] => [
          v.name,
          v.storage_class,
          v.capacity,
          claimOf(v) || null,
          { v: v.phase, s: v.status === "unhealthy" ? "bad" : v.status === "warning" ? "drift" : null },
          v.reclaim_policy,
          v.access_modes.join(", ") || null,
          ...(sharedCluster ? [v.node ?? "any node"] : []),
          v.path,
          v.used_by.join(", ") || null,
          v.created_at ? v.created_at.replace("T", " ").replace("Z", "") : null,
        ]),
      },
    ],
  });

  const Th = ({ k, label, className, title }: { k: SortKey; label: string; className?: string; title?: string }) => {
    const active = sort === k;
    const Icon = !active ? ChevronsUpDown : dir === "asc" ? ChevronUp : ChevronDown;
    return (
      <th className={className} title={title} aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}>
        <button type="button" onClick={() => onSort(k)}>
          {label}
          <Icon size={13} className="sort-icon" aria-hidden />
        </button>
      </th>
    );
  };

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="services-bar">
        <div className="toolbar">
          <h2 className="section-title">
            Persistent Volumes <span className="count">{shown.length === volumes.length ? volumes.length : `${shown.length} of ${volumes.length}`}</span>
          </h2>
          {released.length > 0 && (
            <label
              className="toggle"
              title={canDelete ? "Show only the Released volumes (their claim was deleted) and tick them all for deleting" : "Show only the Released volumes (their claim was deleted)"}
            >
              <input type="checkbox" checked={onlyReleased} onChange={(e) => showOnlyReleased(e.target.checked)} />
              Only Released ({released.length})
            </label>
          )}
          {canDelete && released.length > 0 && (
            <button
              type="button"
              className="btn small-btn danger"
              onClick={remove}
              disabled={!picked.size || busy}
              title={picked.size ? "Delete the ticked Released volumes" : "Tick the Released volumes to delete first"}
            >
              <Trash2 size={15} aria-hidden />
              {busy ? "Deleting…" : picked.size ? `Delete ${plural(picked.size, "volume")}` : "Delete Released volumes"}
            </button>
          )}
        </div>
        <div className="toolbar">
          <label className="search">
            <Search size={14} aria-hidden />
            <input
              className="input"
              type="search"
              placeholder="Name, claim, storage class, status…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Filter volumes"
            />
          </label>
          <ExportButtons name={`persistent-volumes-${vmName}`} book={book} disabled={!shown.length} />
        </div>
      </div>
      {note && (
        <div className={`${note.tone === "error" ? "error-box" : note.tone === "note" ? "note-box" : "message ok-box"} dismissable`} role="status">
          <span>{note.text}</span>
          <button type="button" className="btn ghost small-btn" onClick={() => setNote(null)} aria-label="Dismiss">
            <X size={15} aria-hidden />
          </button>
        </div>
      )}
      {shown.length > 0 ? (
        <div className="panel table-wrap" style={{ padding: 0 }}>
          <table className="svc-table pvol-table">
            <colgroup>
              {canDelete && released.length > 0 && <col style={{ width: 44 }} />}
              <col style={{ width: "27%" }} />
              <col style={{ width: 150 }} />
              <col style={{ width: 100 }} />
              <col style={{ width: "27%" }} />
              {sharedCluster && <col style={{ width: 190 }} />}
              <col style={{ width: 120 }} />
              <col style={{ width: 90 }} />
              <col style={{ width: 130 }} />
            </colgroup>
            <thead>
              <tr>
                {canDelete && released.length > 0 && (
                  <th className="pvol-check">
                    <input
                      type="checkbox"
                      checked={allPicked}
                      disabled={!shownReleased.length || busy}
                      onChange={() =>
                        setPicked((p) => {
                          const next = new Set(p);
                          for (const v of shownReleased) {
                            if (allPicked) next.delete(v.name);
                            else next.add(v.name);
                          }
                          return next;
                        })
                      }
                      aria-label="Tick every Released volume shown"
                      title="Tick every Released volume shown"
                    />
                  </th>
                )}
                <Th k="name" label="Name" />
                <Th k="class" label="Storage Class" />
                <Th k="capacity" label="Capacity" className="num" />
                <Th k="claim" label="Claim" />
                {sharedCluster && <Th k="node" label="Node" title="The VM the volume's data is on" />}
                <Th k="reclaim" label="Reclaim policy" title="What happens to the volume once its claim is deleted: Retain keeps it (it becomes Released), Delete removes it and its data" />
                <Th k="age" label="Age" />
                <Th k="status" label="Status" />
              </tr>
            </thead>
            <tbody>
              {shown.map((v) => {
                const isReleased = v.phase === RELEASED;
                const details = [
                  v.source && `Source: ${v.source}`,
                  v.path && `Path: ${v.path}`,
                  v.access_modes.length > 0 && `Access modes: ${v.access_modes.join(", ")}`,
                  v.volume_mode && `Volume mode: ${v.volume_mode}`,
                ]
                  .filter(Boolean)
                  .join("\n");
                return (
                  <tr key={v.name} className={picked.has(v.name) ? "picked" : undefined}>
                    {canDelete && released.length > 0 && (
                      <td className="pvol-check">
                        {isReleased && (
                          <input
                            type="checkbox"
                            checked={picked.has(v.name)}
                            disabled={busy}
                            onChange={() => toggle(v.name)}
                            aria-label={`Tick ${v.name} to delete it`}
                          />
                        )}
                      </td>
                    )}
                    <td title={details}>
                      <span className="pvol-name">{v.name}</span>
                      {v.path && <span className="pvol-path">{v.path}</span>}
                    </td>
                    <td>{v.storage_class ?? <span className="faint">–</span>}</td>
                    <td className="num" title={v.capacity_bytes != null ? `${v.capacity_bytes.toLocaleString()} bytes` : undefined}>
                      {v.capacity ?? "–"}
                    </td>
                    <td title={v.used_by.length ? `Used by ${v.used_by.join(", ")}` : isReleased ? "This claim was deleted" : undefined}>
                      {v.claim_name ? (
                        <>
                          <span className={isReleased ? "pvol-gone" : undefined}>{v.claim_name}</span>
                          <span className="pvol-sub">
                            {v.claim_namespace}
                            {isReleased ? " · claim deleted" : v.used_by.length ? ` · used by ${plural(v.used_by.length, "pod")}` : ""}
                          </span>
                        </>
                      ) : (
                        <span className="faint">–</span>
                      )}
                    </td>
                    {sharedCluster && <td className="small">{v.node ?? <span className="faint">any node</span>}</td>}
                    <td className="small">{v.reclaim_policy ?? "–"}</td>
                    <td className="small" title={v.created_at ?? undefined}>
                      {age(v.created_at, checkedAt)}
                    </td>
                    <td>
                      <StatusBadge
                        status={v.status}
                        label={v.phase}
                        size="sm"
                        title={[PHASE_NOTE[v.phase], v.reason, v.message].filter(Boolean).join("\n")}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="panel empty-inline">
          {volumes.length ? "No volumes match." : "No persistent volumes on this VM."}
        </div>
      )}
      <div className="small faint">
        Released: its claim was deleted and its reclaim policy (Retain) kept the volume; nothing can use it again.
        {canDelete && released.length > 0
          ? " Tick Released volumes to delete them. Only the PersistentVolume goes: its data stays on the disk until removed by hand."
          : !canDelete && released.length > 0
            ? " Deleting Released volumes is turned off in the settings (or the app does not listen on 127.0.0.1 only)."
            : ""}
      </div>
    </section>
  );
}
