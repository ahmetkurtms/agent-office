import { ArrowLeft, ChevronRight, CircleAlert, Clock, FlaskConical, KeyRound, Loader2, Plus, RefreshCw, Server, Settings } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, useNavifyJobs, usePolling } from "./api";
import { Intro } from "./components/Intro";
import { timeAgo, timeLeft, timeUntil } from "./format";
import { EMBEDDED, useTheme } from "./hooks";
import { AddPage } from "./pages/AddPage";
import { HardwarePage } from "./pages/Hardware";
import { OverviewPage } from "./pages/Overview";
import { PodVersionsPage } from "./pages/PodVersions";
import { ReleaseVariablesPage } from "./pages/ReleaseVariables";
import { SettingsPage } from "./pages/Settings";
import { VMView } from "./pages/VMView";
import { jobPending } from "./types";

function useHashRoute(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

/**
 * Back that stays inside the dashboard: returns to the previous dashboard page, or to the overview
 * when this page was opened directly (a link, a bookmark) and there is no dashboard page to go back to.
 * Each history entry remembers how many dashboard pages came before it (history.state.depth), so this
 * also works after a reload and with the browser's own back/forward buttons.
 *
 * In the UltraCU Home the dashboard is a frame, and the frame shares one history with the Home: its tab
 * switches (#home, #vm…) are entries too, so history.back() could leave the dashboard and show the Home.
 * There Back does not walk the history: it turns this entry into the previous dashboard page (kept here,
 * by depth) or, if that is not known, into the overview.
 */
function useInAppBack(hash: string): () => void {
  const depth = useRef(0);
  const started = useRef(false);
  const trail = useRef<string[]>([]); // the dashboard page seen at each depth, for Back in the Home
  useEffect(() => {
    const state = window.history.state as { depth?: number } | null;
    if (typeof state?.depth === "number") {
      depth.current = state.depth; // back/forward or reload onto a known page
    } else {
      depth.current = started.current ? depth.current + 1 : 0; // a new page (or the first one)
      window.history.replaceState({ ...state, depth: depth.current }, "");
    }
    trail.current[depth.current] = hash;
    trail.current.length = depth.current + 1;
    started.current = true;
  }, [hash]);
  return () => {
    if (!EMBEDDED) {
      if (depth.current > 0) window.history.back();
      else window.location.hash = "#/";
      return;
    }
    const to = depth.current > 0 ? depth.current - 1 : 0;
    const target = (depth.current > 0 && trail.current[to]) || "#/";
    window.history.replaceState({ ...(window.history.state as object | null), depth: to }, "", target);
    window.dispatchEvent(new HashChangeEvent("hashchange")); // replaceState fires none: tell the router
  };
}

function useNow(everyMs = 1000): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), everyMs);
    return () => clearInterval(t);
  }, [everyMs]);
  return now;
}

export default function App() {
  const hash = useHashRoute();
  const goBack = useInAppBack(hash);
  const now = useNow();
  useTheme(); // set for every tool in UltraCU's Settings › Appearance
  // Every 30 s; every 5 s while something is under way whose outcome changes the page (a check, or a new kubeconfig
  // being fetched for a VM that could not be reached), so the page shows it as soon as it is there.
  const [busyBackend, setBusyBackend] = useState(false);
  const overview = usePolling(api.overview, busyBackend ? 5_000 : 30_000);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  // Navify downloads run in the backend: the overview picks up each VM as its job moves on
  const navify = useNavifyJobs(!!overview.data && !overview.data.demo, () => overview.reload());
  const navifyPending = navify.jobs.filter(jobPending).length;
  const navifyFailed = navify.jobs.filter((j) => j.state === "failed").length;

  // #/vm/<cluster>/<node>, optionally ?pod=<namespace/name> to open that pod's side panel
  const match = hash.match(/^#\/vm\/([^/?]+)\/([^/?]+)(?:\?pod=(.+))?$/);
  const clusterId = match ? decodeURIComponent(match[1]) : null;
  const node = match ? decodeURIComponent(match[2]) : null;
  const podParam = match?.[3] ? decodeURIComponent(match[3]) : null;
  const onSettings = hash === "#/settings";
  const onAdd = hash === "#/add";
  const onVersions = hash === "#/versions";
  const onHardware = hash === "#/hardware";
  const onRelease = hash === "#/release-variables";
  const o = overview.data;
  // VMs that could not be reached and get a new kubeconfig from Navify: Check all VMs is over, but they are checked
  // again on their own once it arrives (minutes, up to 3 at a time)
  const renewingVMs = (o?.vms ?? []).filter((v) => !v.reachable && v.kubeconfig_renewing).length;
  const backendWorking = !!o && (o.running || o.checking.length > 0 || renewingVMs > 0);
  useEffect(() => setBusyBackend(backendWorking), [backendWorking]);
  const activeKey = clusterId && node ? `${clusterId}/${node}` : null;
  const activeVM = o?.vms.find((v) => v.key === activeKey);
  // No VM yet (and not demo data): the home page is the Add VMs page, greeting. It stays while VMs come in, so
  // the progress of the ones still downloading does not vanish, until "Go to the dashboard" or another page.
  const firstRun = !!o && !o.demo && o.vms.length === 0;
  const onHome = !onSettings && !onAdd && !onVersions && !onHardware && !onRelease && !clusterId;
  const [welcome, setWelcome] = useState(false);
  useEffect(() => {
    if (firstRun && onHome) setWelcome(true);
    if (!onHome) setWelcome(false);
  }, [firstRun, onHome]);
  const showWelcome = onHome && (firstRun || welcome);
  const crumb = activeKey ? activeVM?.name ?? node : onSettings ? "Settings" : onAdd ? "Add VMs" : onVersions ? "Pod versions" : onHardware ? "Hardware" : onRelease ? "Release variables" : null;
  const openAdd = () => (window.location.hash = "#/add");
  const reloadAll = () => {
    overview.reload();
    setRefreshKey((k) => k + 1);
  };

  async function refresh() {
    setRefreshing(true);
    setRefreshError(null);
    try {
      await api.refresh(clusterId ?? undefined);
      await overview.reload();
      setRefreshKey((k) => k + 1);
    } catch (e) {
      setRefreshError(e instanceof Error ? e.message : String(e));
    } finally {
      setRefreshing(false);
    }
  }

  // Check all VMs waits while all VMs are being checked; Check this VM only while this VM is being checked (a check
  // of one VM, such as after a kubeconfig renewal, holds up no other).
  const busy = refreshing || (clusterId ? !!o?.checking?.includes(clusterId) : o?.running);
  // the Navify token: expired (Navify refused it, or it says so), or expiring within a day if it says when
  const token = o?.navify_token;
  const tokenLeftMs = token?.expires_at ? Date.parse(token.expires_at) - now : NaN;
  const tokenNote =
    !token || onAdd || showWelcome // the Add VMs page shows it in its Connect card
      ? null
      : token.state === "expired"
        ? "expired"
        : token.state !== "none" && tokenLeftMs > 0 && tokenLeftMs < 24 * 3600_000
          ? "soon"
          : null;

  return (
    <div className="main">
      <Intro />
      <header className="topbar">
        {crumb && (
          <button type="button" className="btn back-btn" onClick={goBack} title="Back to the previous page">
            <ArrowLeft size={16} aria-hidden /> Back
          </button>
        )}
        {/* in the UltraCU Home the tab is already called VM Dashboard: here this link is just "All VMs" */}
        <a className="brand" href="#/" title="All VMs">
          {!EMBEDDED && (
            <span className="brand-mark" aria-hidden>
              <Server size={17} />
            </span>
          )}
          {EMBEDDED ? "All VMs" : "VM Dashboard"}
        </a>
        {crumb && (
          <h1 className="page-title">
            <ChevronRight size={16} className="crumb-sep" aria-hidden />
            <span className="ellipsis" title={crumb ?? ""}>
              {crumb}
            </span>
          </h1>
        )}
        {o && !showWelcome && (
          <span className="check-info" title={o.last_run_at ?? ""}>
            <Clock size={15} aria-hidden />
            {o.running ? "Checking now…" : `Checked ${timeAgo(o.last_run_at, now)} · next in ${timeUntil(o.next_run_at, now)}`}
          </span>
        )}
        {o && !showWelcome && !o.running && renewingVMs > 0 && (
          <span className="check-info" title="These VMs could not be reached: their kubeconfig may have expired. Each is checked again on its own as soon as Navify gives a new one (this can take a few minutes); the page shows it then.">
            <Loader2 size={15} className="spin" aria-hidden />
            Getting new kubeconfigs for {renewingVMs} VM{renewingVMs > 1 ? "s" : ""}…
          </span>
        )}
        {/* the welcome page is the landing page: nothing to set or check yet, and adding VMs is the page itself */}
        {!showWelcome && (
          <div className="topbar-actions">
            {/* on the Add VMs page the progress and the adding are on the page itself */}
            {!onAdd && (navifyPending > 0 || navifyFailed > 0) && (
              <button
                className={`btn ${navifyPending ? "" : "text-unhealthy"}`}
                onClick={openAdd}
                title="VMs being added from Navify in the background: show their progress"
              >
                {navifyPending ? <Loader2 size={15} className="spin" aria-hidden /> : <CircleAlert size={15} aria-hidden />}
                {navifyPending ? `Adding ${navifyPending} VM${navifyPending > 1 ? "s" : ""}…` : `${navifyFailed} not added`}
              </button>
            )}
            <a className={`btn ${onSettings ? "active" : ""}`} href="#/settings" title="Settings" aria-current={onSettings ? "page" : undefined}>
              <Settings size={16} aria-hidden /> Settings
            </a>
            {!onAdd && (
              <button
                className="btn"
                onClick={openAdd}
                disabled={!o || o.demo}
                title={o?.demo ? "Not available with demo data" : "Add VMs from Navify or from a kubeconfig"}
              >
                <Plus size={16} aria-hidden /> Add VM
              </button>
            )}
            {!onSettings && !onAdd && (
              <button className="btn primary" onClick={refresh} disabled={!!busy}>
                <RefreshCw size={15} className={busy ? "spin" : undefined} aria-hidden />
                {busy ? "Checking…" : clusterId ? "Check this VM" : "Check all VMs"}
              </button>
            )}
          </div>
        )}
      </header>

      {tokenNote && token && (
        <div className={`token-banner is-${tokenNote}`} role={tokenNote === "expired" ? "alert" : "note"} title={token.message ?? undefined}>
          <KeyRound size={15} aria-hidden />
          {tokenNote === "expired" ? (
            <span>
              <strong>Navify token expired.</strong> Kubeconfigs from Navify cannot be renewed, and no VM can be added from it, until you
              paste a new token.
            </span>
          ) : (
            <span>
              <strong>Navify token expires in {timeLeft(token.expires_at, now)}.</strong> Paste a new one before then to keep kubeconfigs
              renewing.
            </span>
          )}
          <a className="btn small-btn" href="#/add">
            Paste a new token
          </a>
        </div>
      )}
      {o?.demo && (
        <div className="demo-banner" role="note">
          <FlaskConical size={14} aria-hidden /> Demo data: a simulated fleet. Start without <code>--demo</code> to see your clusters.
        </div>
      )}
      <main className="content">
        {overview.error && <div className="error-box">Cannot reach the dashboard backend: {overview.error}</div>}
        {refreshError && <div className="error-box">Check failed: {refreshError}</div>}
        {onSettings ? (
          <SettingsPage onSaved={reloadAll} />
        ) : onAdd || showWelcome ? (
          <AddPage
            first={showWelcome}
            onDone={showWelcome && !firstRun ? () => setWelcome(false) : undefined}
            jobs={navify.jobs}
            onJobs={navify.show}
            onAdded={reloadAll}
          />
        ) : onRelease ? (
          <ReleaseVariablesPage />
        ) : onHardware ? (
          <HardwarePage refreshKey={refreshKey + (o?.last_run_at ? Date.parse(o.last_run_at) : 0)} />
        ) : onVersions ? (
          <PodVersionsPage
            defaultNamespace={o?.default_namespace ?? ""}
            refreshKey={refreshKey + (o?.last_run_at ? Date.parse(o.last_run_at) : 0)}
          />
        ) : clusterId && node ? (
          <VMView
            clusterId={clusterId}
            node={node}
            openPod={podParam}
            defaultNamespace={o?.default_namespace ?? ""}
            refreshKey={refreshKey + (o?.last_run_at ? Date.parse(o.last_run_at) : 0)}
            allVMs={o?.vms ?? []}
            onChanged={() => overview.reload()}
            onRemoved={() => {
              window.location.hash = "#/";
              overview.reload();
              setRefreshKey((k) => k + 1);
            }}
          />
        ) : (
          <OverviewPage overview={o} onAddVM={openAdd} onRemoved={reloadAll} key={refreshKey} />
        )}
      </main>
    </div>
  );
}
