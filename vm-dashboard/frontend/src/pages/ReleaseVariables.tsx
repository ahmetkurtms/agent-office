import { ExternalLink, KeyRound, Lock, RefreshCw } from "lucide-react";
import { useState } from "react";
import { api, usePolling } from "../api";
import { ExportButtons, type XlsxBook, type XlsxCell } from "../components/ExportButtons";
import { clockTime, timeAgo } from "../format";
import type { ReleaseVariable, ReleaseVariables } from "../types";

/** The variable shown for one release under one display name. */
export const findVariable = (rv: ReleaseVariables, release: string, label: string) =>
  rv.variables.find((v) => v.release === release && v.label === label);

function Value({ v }: { v: ReleaseVariable | undefined }) {
  if (!v) return <span className="faint">—</span>;
  const name = <span className="rv-name">{v.name}</span>;
  if (!v.found)
    return (
      <span className="rv-cell" title={`The group has no variable ${v.name}`}>
        <span className="faint">not in the group</span>
        {name}
      </span>
    );
  if (v.secret)
    return (
      <span className="rv-cell" title="A secret variable: Azure DevOps never gives out its value">
        <span className="muted">
          <Lock size={13} aria-hidden /> secret
        </span>
        {name}
      </span>
    );
  return (
    <span className="rv-cell" title={`${v.name} = ${v.value ?? ""}`}>
      <span className="rv-value">{v.value || <span className="faint">empty</span>}</span>
      {name}
    </span>
  );
}

/** What a cell holds in the exports. */
function exported(v: ReleaseVariable | undefined): XlsxCell {
  if (!v || !v.found) return { v: "not in the group", s: "muted" };
  if (v.secret) return { v: "secret", s: "muted" };
  return v.value ?? "";
}

function buildBook(rv: ReleaseVariables): XlsxBook {
  return {
    sheets: [
      {
        name: "Release variables",
        columns: [{ label: "Release", align: "left" }, ...rv.labels.map((label) => ({ label }))],
        rows: rv.releases.map((r) => [r, ...rv.labels.map((l) => exported(findVariable(rv, r, l)))]),
      },
      {
        // one line per variable, with its name in the group: to look it up in Azure DevOps
        name: "Variables",
        columns: [{ label: "Release", align: "left" }, { label: "Display name", align: "left" }, { label: "Variable", align: "left" }, { label: "Value" }],
        freeze_cols: 0,
        rows: rv.variables.map((v) => [v.release, v.label, v.name, exported(v)]),
      },
    ],
  };
}

/** The release variables from a variable group in Azure DevOps' Library: one row per release, one column per variable. */
export function ReleaseVariablesPage() {
  const rv = usePolling(() => api.releaseVariables(), 300_000);
  const [reading, setReading] = useState(false);
  const d = rv.data;

  async function readAgain() {
    setReading(true);
    try {
      await api.releaseVariables(true);
      await rv.reload();
    } finally {
      setReading(false);
    }
  }

  if (rv.error && !d) return <div className="error-box">Cannot load the release variables: {rv.error}</div>;
  if (!d) return <p className="muted pad">Reading Azure DevOps…</p>;
  const connect = d.error_kind === "not_connected" || d.error_kind === "rejected" || d.error_kind === "forbidden";

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="section-bar">
        <div className="toolbar">
          <h2 className="section-title">Release variables</h2>
          <code title={d.description ?? undefined}>{d.group}</code>
          {d.project && <span className="small muted">Azure DevOps · {d.project} · Library</span>}
        </div>
        <div className="toolbar">
          {d.library_url && (
            <a className="btn" href={d.library_url} target="_blank" rel="noopener noreferrer" title="Open this variable group in Azure DevOps">
              <ExternalLink size={15} aria-hidden /> Open in Azure DevOps
            </a>
          )}
          <button type="button" className="btn" onClick={readAgain} disabled={reading} title="Read the group from Azure DevOps again (it is otherwise kept for 5 minutes)">
            <RefreshCw size={15} className={reading ? "spin" : undefined} aria-hidden /> {reading ? "Reading…" : "Read again"}
          </button>
          <ExportButtons name="release-variables" book={() => buildBook(d)} disabled={!!d.error} />
        </div>
      </div>

      {d.error ? (
        <div className="error-box" role="alert">
          <strong>Cannot read {d.group}.</strong> {d.error}
          {connect && (
            <p style={{ margin: "8px 0 0" }}>
              <a href="/#home" target="_top" className="btn small-btn">
                <KeyRound size={14} aria-hidden /> Connections on the Home page
              </a>{" "}
              <span className="small muted">The Azure DevOps token needs the Variable Groups (Read) scope.</span>
            </p>
          )}
        </div>
      ) : (
        <p className="muted small" style={{ margin: 0 }}>
          {d.description && <>{d.description}. </>}
          {d.modified_by || d.modified_on ? (
            <span title={d.modified_on ?? undefined}>
              Last changed{d.modified_by ? ` by ${d.modified_by}` : ""}
              {d.modified_on ? ` ${clockTime(d.modified_on)}` : ""}.{" "}
            </span>
          ) : null}
          Read from Azure DevOps {timeAgo(d.fetched_at)}. Hover a value for its variable.
        </p>
      )}

      <div className="panel table-wrap" style={{ padding: 0 }}>
        <table className="vm-table pv-table rv-table">
          <thead>
            <tr>
              <th className="pv-vm">Release</th>
              {d.labels.map((l) => (
                <th key={l} className="mid">
                  {l}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {d.releases.map((r) => (
              <tr key={r}>
                <th scope="row" className="pv-vm rv-release">
                  {r}
                </th>
                {d.labels.map((l) => (
                  <td key={l} className="mid">
                    <Value v={findVariable(d, r, l)} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
