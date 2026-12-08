// UltraCU Home: tabs (each tool in its own frame), live tool summaries, and one place for every tool's credentials.
// Served by the VM Dashboard backend (vm-dashboard/backend), which also holds the API used here.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const el = (tag, attrs = {}, ...kids) => {
    const e = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => { if (v != null && v !== false) (k in e && k !== 'list') ? e[k] = v : e.setAttribute(k, v); });
    kids.flat().forEach(k => k != null && e.append(k));
    return e;
  };

  /* ---------- API ---------- */
  class ApiError extends Error { constructor(msg, status) { super(msg); this.status = status; } }
  async function call(method, path, body) {
    const r = await fetch(path, body === undefined ? { method } : { method, headers:{ 'Content-Type':'application/json' }, body:JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const d = data && data.detail;
      throw new ApiError(typeof d === 'string' ? d : Array.isArray(d) ? d.map(x => x.msg).join(' ') : r.status + ' ' + r.statusText, r.status);
    }
    return data;
  }

  /* ---------- old dashboard links (http://127.0.0.1:8000/#/vm/...) now live under /vm/ ---------- */
  if (location.hash.startsWith('#/')) { location.replace('/vm/' + location.hash); return; }

  /* ---------- tabs ---------- */
  const TABS = ['home', 'vm', 'sync', 'office'];
  function showTab() {
    const tab = TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'home';
    document.querySelectorAll('.tab').forEach(a => {
      const on = a.dataset.tab === tab;
      a.classList.toggle('active', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    document.querySelectorAll('.panel').forEach(p => {
      const on = p.dataset.panel === tab;
      p.hidden = !on;
      if (on && p.dataset.src && !p.firstElementChild) p.append(el('iframe', { src:p.dataset.src, title:p.dataset.title }));
    });
    const panel = document.querySelector(`.panel[data-panel="${tab}"]`);
    document.title = panel && panel.dataset.title ? 'UltraCU · ' + panel.dataset.title : 'UltraCU';
    if (tab === 'home') refreshHome();
  }
  addEventListener('hashchange', showTab);
  // the VM Dashboard's theme choice applies here too, also when changed in its tab
  addEventListener('storage', e => {
    if (e.key !== 'theme') return;
    let t = null; try { t = JSON.parse(e.newValue); } catch {}
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
    else document.documentElement.removeAttribute('data-theme');
  });

  /* ---------- tool summaries ---------- */
  const ago = iso => {
    if (!iso) return 'not yet';
    const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
    return m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.round(m / 60) + ' h ago' : Math.round(m / 1440) + ' d ago';
  };
  async function loadVmSummary() {
    const box = $('vm-live');
    try {
      const o = await call('GET', '/api/overview');
      const vms = o.vms || [];
      const count = s => vms.filter(v => v.status === s).length;
      const attention = vms.length - count('healthy') - count('pending');
      box.replaceChildren(
        el('span', {}, vms.length + (vms.length === 1 ? ' VM' : ' VMs')),
        el('span', { className:'dot', style:'--c:var(--healthy)' }, count('healthy') + ' healthy'),
        attention ? el('span', { className:'dot', style:'--c:var(--unhealthy)' }, attention + ' need attention') : null,
        el('span', { className:'muted' }, o.running ? 'checking now…' : 'checked ' + ago(o.last_run_at)),
        o.demo ? el('span', { className:'muted' }, 'demo data') : null,
      );
      if (!vms.length && !o.demo) box.replaceChildren(el('span', {}, 'No VMs yet: add them from Navify (connect below) or a kubeconfig'));
    } catch {
      box.replaceChildren(el('span', { className:'muted' }, 'Not available: the app\'s server is not running'));
    }
  }

  async function loadOfficeSummary() {
    const box = $('office-live');
    try { // demo data until the office has its backend: the agents and rooms it shows
      const d = await (await fetch('/office/demo-data.json', { cache:'no-store' })).json();
      const agents = (d.agents || []).filter(a => a.id !== 'ceo'), rooms = new Set(agents.map(a => a.room));
      box.replaceChildren(el('span', {}, agents.length + ' agents in ' + rooms.size + ' rooms'), el('span', { className:'muted' }, 'demo data'));
    } catch {
      box.replaceChildren(el('span', { className:'muted' }, 'Not available'));
    }
  }

  /* ---------- connections ---------- */
  // Navify has its own endpoints in the VM Dashboard (the token renews kubeconfigs); the rest go to /api/credentials.
  const SERVICES = [
    { id:'azure_devops', name:'Azure DevOps', use:'For the Azure DevOps tool (work items, builds): not connected to a tool yet.',
      url:['Organization URL', 'https://dev.azure.com/your-org'], user:null, secret:'Personal access token' },
    { id:'retina', name:'Retina', use:'For the Retina tool (test results): not connected to a tool yet.',
      url:['Retina address', 'https://'], user:'User name', secret:'Password or API token' },
    { id:'codebase', name:'Codebase', use:'For the code repository the agents work on: not connected to a tool yet.',
      url:['Repository URL', 'https://'], user:'User name', secret:'Access token' },
  ];
  let state = { navify:null, creds:null, offline:false };

  function field(label, attrs) {
    const input = el('input', { autocomplete:'off', ...attrs });
    return [el('label', { className:'field' }, label, input), input];
  }
  function card(name, use, pill, body, actions, msg) {
    return el('article', { className:'conn' },
      el('div', { className:'conn-head' }, el('h3', {}, name), pill),
      el('p', { className:'conn-for' }, use), ...body,
      el('div', { className:'conn-actions' }, ...actions, msg));
  }
  const pill = (text, cls = '') => el('span', { className:'pill ' + cls }, text);
  const message = () => el('span', { className:'conn-msg', role:'status' });
  const say = (m, text, error = false) => { m.textContent = text; m.classList.toggle('error', error); };
  async function busy(buttons, work) { buttons.forEach(b => { b.disabled = true; }); try { await work(); } finally { buttons.forEach(b => { b.disabled = false; }); } }

  function navifyCard() {
    const s = state.navify, tok = s && s.token || { state:'none' };
    const left = tok.expires_at ? Date.parse(tok.expires_at) - Date.now() : NaN;
    const p = !s ? pill('Unknown') : tok.state === 'ok' ? pill(left > 0 && left < 864e5 ? 'Expires in ' + Math.ceil(left / 36e5) + ' h' : 'Connected', left > 0 && left < 864e5 ? 'warn' : 'ok')
      : tok.state === 'expired' ? pill('Expired', 'bad') : tok.state === 'unchecked' ? pill('Saved', 'warn') : pill('Not connected');
    const [box, input] = field(tok.state === 'none' ? 'Control Plane API token' : 'New token (replaces the saved one)', { type:'password', placeholder:'na-cpapi-…' });
    const m = message(), save = el('button', { className:'btn primary', type:'button' }, 'Connect'), remove = el('button', { className:'btn link', type:'button' }, 'Remove');
    const available = s && s.available;
    if (!available) { input.disabled = save.disabled = remove.disabled = true; say(m, s ? 'Not available with demo data.' : ''); }
    if (tok.state === 'none') remove.hidden = true;
    if (tok.state === 'expired' && tok.message) say(m, tok.message, true);
    save.onclick = () => busy([save, remove], async () => {
      const token = input.value.trim(); if (!token) { input.focus(); return; }
      say(m, 'Checking the token with Navify…');
      try {
        await call('POST', '/api/navify/token', { token });
        try {
          const d = await call('POST', '/api/navify/edges', {});
          const n = (d.edges || []).length;
          input.value = ''; await refreshConnections();
          say(navifyMsg(), 'Connected · ' + n + (n === 1 ? ' VM' : ' VMs') + ' available to add in VM Dashboard › Add VM.');
        } catch (e) {
          if (e.status === 401 || e.status === 403) { // a new token Navify refuses is not kept (likely a typo)
            await call('POST', '/api/navify/token', { token:null }).catch(() => {});
            say(m, 'Navify refused this token: ' + e.message, true);
          } else { input.value = ''; await refreshConnections(); say(navifyMsg(), 'Saved, but Navify could not be reached: ' + e.message, true); }
        }
      } catch (e) { say(m, e.message, true); }
    });
    remove.onclick = () => busy([save, remove], async () => {
      try { await call('POST', '/api/navify/token', { token:null }); await refreshConnections(); } catch (e) { say(m, e.message, true); }
    });
    input.onkeydown = e => { if (e.key === 'Enter') save.click(); };
    return card('Navify', 'VM Dashboard: lists VMs to add and renews their kubeconfigs (without a token it signs in with kubelogin).', p, [box], [save, remove], m);
  }
  const navifyMsg = () => document.querySelector('[data-conn="navify"] .conn-msg') || el('span');

  function credCard(svc) {
    const v = state.creds && state.creds[svc.id] || {};
    const p = v.secret_set ? pill('Saved', 'ok') : v.url ? pill('No token', 'warn') : pill('Not set');
    const [urlBox, url] = field(svc.url[0], { type:'url', placeholder:svc.url[1], value:v.url || '' });
    const [userBox, user] = svc.user ? field(svc.user, { type:'text', value:v.user || '' }) : [null, null];
    const [secBox, secret] = field(svc.secret + (v.secret_set ? ' (saved)' : ''), { type:'password', placeholder:v.secret_set ? '••••••••  leave empty to keep' : '' });
    const m = message(), save = el('button', { className:'btn primary', type:'button' }, 'Save'), remove = el('button', { className:'btn link', type:'button' }, 'Remove');
    if (!v.saved_at) remove.hidden = true; else say(m, 'Saved ' + ago(v.saved_at));
    if (state.offline) [url, user, secret, save].forEach(x => { if (x) x.disabled = true; });
    save.onclick = () => busy([save, remove], async () => {
      try {
        await call('PUT', '/api/credentials/' + svc.id, { url:url.value.trim() || null, user:user ? user.value.trim() || null : null, secret:secret.value || null });
        await refreshConnections();
      } catch (e) { say(m, e.message, true); }
    });
    remove.onclick = () => busy([save, remove], async () => {
      if (!confirm('Remove the saved ' + svc.name + ' details from this computer?')) return;
      try { await call('DELETE', '/api/credentials/' + svc.id); await refreshConnections(); } catch (e) { say(m, e.message, true); }
    });
    [url, user, secret].forEach(x => { if (x) x.onkeydown = e => { if (e.key === 'Enter') save.click(); }; });
    return card(svc.name, svc.use, p, [urlBox, userBox, secBox].filter(Boolean), [save, remove], m);
  }

  function renderConnections() {
    const navify = navifyCard(); navify.dataset.conn = 'navify';
    $('connections').replaceChildren(navify, ...SERVICES.map(s => { const c = credCard(s); c.dataset.conn = s.id; return c; }));
    $('offline').hidden = !state.offline;
    const done = [state.navify && state.navify.token && state.navify.token.state === 'ok', ...SERVICES.map(s => state.creds && state.creds[s.id] && state.creds[s.id].secret_set)].filter(Boolean).length;
    $('conn-summary').textContent = state.offline ? '' : done + ' of ' + (SERVICES.length + 1) + ' connected';
  }
  async function refreshConnections() {
    const [navify, creds] = await Promise.allSettled([call('GET', '/api/navify/status'), call('GET', '/api/credentials')]);
    state = { navify:navify.value || null, creds:creds.value || null, offline:creds.status === 'rejected' };
    renderConnections();
  }

  let lastHome = 0;
  function refreshHome() {
    if (Date.now() - lastHome < 2000) return;
    lastHome = Date.now();
    loadVmSummary(); loadOfficeSummary(); refreshConnections();
  }
  setInterval(() => { if (!$('panel-home').hidden) { lastHome = 0; loadVmSummary(); } }, 60000);
  showTab();
})();
