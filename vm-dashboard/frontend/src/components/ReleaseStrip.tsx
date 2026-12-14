import { ChevronRight, Lock } from "lucide-react";
import { api, usePolling } from "../api";
import { findVariable } from "../pages/ReleaseVariables";
import type { ReleaseVariable } from "../types";

function Value({ v }: { v: ReleaseVariable | undefined }) {
  if (!v || !v.found) return <span className="faint" title={v ? `The group has no variable ${v.name}` : undefined}>—</span>;
  if (v.secret)
    return (
      <span className="muted" title={`${v.name} is a secret variable`}>
        <Lock size={12} aria-hidden /> secret
      </span>
    );
  return <span title={v.name}>{v.value || <span className="faint">empty</span>}</span>;
}

/** The release variables in two short rows on the main page, read from Azure DevOps when the page opens. The full
 *  page (Details) has the variable names, who changed them and the exports. */
export function ReleaseStrip() {
  const rv = usePolling(() => api.releaseVariables(), 300_000); // the backend keeps a read for 5 minutes too
  const d = rv.data;
  const details = (
    <a className="btn link small rv-details" href="#/release-variables">
      Details <ChevronRight size={14} aria-hidden />
    </a>
  );
  let body;
  if (!d) body = <span className="small muted">{rv.error ? `Cannot load the release variables: ${rv.error}` : "Reading Azure DevOps…"}</span>;
  else if (d.error)
    body = (
      <span className="small text-warning" title={d.error}>
        {d.error_kind === "not_connected"
          ? "Connect Azure DevOps on the Home page (Connections) to see them here."
          : `Cannot read ${d.group} from Azure DevOps: ${d.error_kind === "forbidden" ? "the token needs Variable Groups (Read)" : d.error_kind === "rejected" ? "the token was refused" : "see Details"}.`}
      </span>
    );
  else
    body = (
      <table className="rv-mini">
        <thead>
          <tr>
            <th aria-label="Release" />
            {d.labels.map((l) => (
              <th key={l}>{l}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {d.releases.map((r) => (
            <tr key={r}>
              <th scope="row">{r}</th>
              {d.labels.map((l) => (
                <td key={l}>
                  <Value v={findVariable(d, r, l)} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    );
  return (
    <section className="panel rv-strip" aria-label="Release variables">
      <h2 className="panel-title" title={d ? `${d.group} (Azure DevOps Library)` : undefined}>
        Release variables
      </h2>
      <div className="rv-strip-body">{body}</div>
      {details}
    </section>
  );
}
