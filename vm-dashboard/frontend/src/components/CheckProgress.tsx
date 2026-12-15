import { CircleCheck, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { CheckProgress as Progress } from "../types";

const POLL_MS = 1_000;
const SLOW_SECONDS = 30; // a step this long is called out: the VM is slow to answer, or a sign-in waits for you
const DONE_SHOWN_MS = 8_000; // how long "Checked 24 VMs in 1 min 5 s" stays after a check of all VMs
const MAX_LINES = 4; // checks listed one per line; the rest as "+ N more"

/** 65 -> "1 min 5 s" */
function duration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

interface Props {
  active: boolean; // the overview says a check runs (all VMs or some), or the page just asked for one
}

/** Under the top bar while VMs are being checked: a progress bar for Check all VMs (VMs done of all) and what each
 *  check is doing right now, so a slow VM or a sign-in waiting in the browser is told apart from a stuck page. */
export function CheckProgress({ active }: Props) {
  const [p, setP] = useState<Progress | null>(null);
  const [finished, setFinished] = useState<Progress["last"]>(null); // shown for a moment after a check of all VMs
  const wasRunning = useRef(false);

  const busy = active || !!p?.running || (p?.current.length ?? 0) > 0;
  useEffect(() => {
    if (!busy) return;
    let stop = false;
    const load = async () => {
      try {
        const next = await api.checkProgress();
        if (stop) return;
        setP(next);
        if (wasRunning.current && !next.running && next.last) setFinished(next.last);
        wasRunning.current = next.running;
      } catch {
        /* the overview shows when the backend cannot be reached */
      }
    };
    load();
    const t = setInterval(load, POLL_MS);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, [busy]);

  useEffect(() => {
    if (!finished) return;
    const t = setTimeout(() => setFinished(null), DONE_SHOWN_MS);
    return () => clearTimeout(t);
  }, [finished]);

  const running = !!p?.running;
  const current = p?.current ?? [];
  if (!running && !current.length) {
    if (active) {
      // asked for, not under way yet (the request is on its way)
      return (
        <div className="check-progress" role="status">
          <div className="cp-head">
            <Loader2 size={14} className="spin" aria-hidden /> Starting the check…
          </div>
          <div className="cp-bar indeterminate" aria-hidden>
            <span />
          </div>
        </div>
      );
    }
    if (!finished) return null;
    return (
      <div className="check-progress is-done" role="status">
        <div className="cp-head">
          <CircleCheck size={14} aria-hidden /> Checked {finished.checked} VM{finished.checked === 1 ? "" : "s"} in {duration(finished.seconds)}.
        </div>
      </div>
    );
  }

  const total = p?.total ?? 0;
  const done = p?.done ?? 0;
  const known = running && total > 0;
  const pct = known ? Math.round((done / total) * 100) : 0;
  const shown = current.slice(0, MAX_LINES);
  return (
    <div className="check-progress" role="status" aria-live="polite">
      <div className="cp-head">
        <Loader2 size={14} className="spin" aria-hidden />
        {running ? (
          <>
            <strong>Checking all VMs</strong>
            {known ? (
              <span>
                {done} of {total} done
              </span>
            ) : (
              <span>{p?.step ?? "Starting"}…</span>
            )}
            {p?.elapsed_seconds != null && <span className="faint">{duration(p.elapsed_seconds)}</span>}
          </>
        ) : (
          <strong>Checking {current.length === 1 ? current[0].name : `${current.length} VMs`}</strong>
        )}
        {known && <span className="cp-pct">{pct}%</span>}
      </div>
      <div
        className={`cp-bar${known ? "" : " indeterminate"}`}
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={known ? total : undefined}
        aria-valuenow={known ? done : undefined}
        aria-label="VMs checked"
      >
        <span style={known ? { width: `${Math.max(pct, 2)}%` } : undefined} />
      </div>
      {shown.length > 0 && (
        <ul className="cp-steps">
          {shown.map((c) => {
            const slow = c.seconds >= SLOW_SECONDS;
            return (
              <li key={c.id} className={slow ? "slow" : undefined}>
                <span className="cp-vm">{c.name}</span>
                <span>{c.step}…</span>
                <span className="faint">{duration(c.seconds)}</span>
                {slow && (
                  <span className="cp-slow">
                    {c.step.startsWith("Signing in")
                      ? "finish the sign-in in the browser if one opened"
                      : "slow to answer; it gives up after the timeout and shows as unreachable"}
                  </span>
                )}
              </li>
            );
          })}
          {current.length > shown.length && <li className="faint">+ {current.length - shown.length} more</li>}
        </ul>
      )}
    </div>
  );
}
