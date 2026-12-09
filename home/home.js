// UltraCU Home: tabs (each tool in its own frame), live tool summaries, and one place for every tool's credentials.
// Served by the VM Dashboard backend (vm-dashboard/backend), which also holds the API used here.
// A tool opens only once its connections work (GET /api/tools): until then its tab shows what to connect here.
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

  /* ---------- which tools may open ---------- */
  const TABS = ['home', 'vm', 'sync', 'office'];
  const GATED = { vm:'VM Dashboard', sync:'Test Case Sync' }; // tab -> name; the others need no connection
  // which connections each gated tool uses: when one changes, the tool's frame is loaded again with it
  const USES = { navify:'vm', azure_devops:'sync', retina:'sync', codebase:'sync' };
  let access = null; // GET /api/tools; null: not known (yet), or the server is not running
  let scrollTo = null; // a connection card to show once the Home tab has drawn them

  async function refreshAccess() {
    try { access = await call('GET', '/api/tools'); } catch { access = null; }
    document.querySelectorAll('.tab').forEach(a => {
      const t = a.dataset.tab, locked = !!GATED[t] && !(access && access[t] && access[t].ready);
      a.classList.toggle('locked', locked);
      if (locked) a.title = GATED[t] + (access ? ': connect ' + (access[t].needs.map(n => n.name).join(' and ') || 'it') + ' on Home first' : ': the app\'s server is not running');
      else a.removeAttribute('title');
    });
    renderToolCards();
    return access;
  }
  const isOpen = tab => !GATED[tab] || !!(access && access[tab] && access[tab].ready);

  /* ---------- tabs ---------- */
  function showTab() {
    const tab = TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'home';
    const open = isOpen(tab);
    document.querySelectorAll('.tab').forEach(a => {
      const on = a.dataset.tab === tab;
      a.classList.toggle('active', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    document.querySelectorAll('.panel[data-panel]').forEach(p => {
      const on = p.dataset.panel === tab && open;
      p.hidden = !on;
      if (on && p.dataset.src && !p.firstElementChild) p.append(el('iframe', { src:p.dataset.src, title:p.dataset.title }));
    });
    $('panel-locked').hidden = open;
    if (!open) renderLocked(tab);
    const panel = document.querySelector(`.panel[data-panel="${tab}"]`);
    document.title = panel && panel.dataset.title ? 'UltraCU · ' + panel.dataset.title : 'UltraCU';
    if (tab === 'home') refreshHome();
  }
  // a locked tab is checked again when it is opened (the connection may have been fixed in the meantime)
  addEventListener('hashchange', () => {
    showTab();
    const tab = location.hash.slice(1);
    if (GATED[tab] && !isOpen(tab)) refreshAccess().then(() => { if (location.hash.slice(1) === tab && isOpen(tab)) showTab(); });
  });

  function renderLocked(tab) {
    const a = access && access[tab];
    $('locked-title').textContent = GATED[tab] + (a && a.needs.length ? ' needs ' + a.needs.map(n => n.name).join(' and ') : ' is not available');
    $('locked-text').textContent = !access
      ? 'The app\'s server is not running. Start it with start.bat (Mac: ./start.command) and open http://127.0.0.1:8000.'
      : a.available === false ? 'The test-case-sync folder is missing next to vm-dashboard.'
      : 'Connect ' + (a.needs.length > 1 ? 'them' : 'it') + ' once on the Home page: the connection is saved on this computer and ' + GATED[tab] + ' opens here as soon as it works.';
    $('locked-needs').replaceChildren(...(a ? a.needs : []).map(n => el('li', {}, el('b', {}, n.name), ': ' + n.why)));
    const first = a && a.needs[0];
    $('locked-go').hidden = !first;
    $('locked-go').onclick = () => { scrollTo = first && first.id; };
  }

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
  const needsLine = a => el('span', { className:'dot', style:'--c:var(--warning)' }, 'Connect ' + a.needs.map(n => n.name).join(' and ') + ' below to open it');

  let vmOverview = null; // the last /api/overview (undefined: not reachable)
  async function loadVmSummary() {
    try { vmOverview = await call('GET', '/api/overview'); } catch { vmOverview = undefined; }
    renderToolCards();
  }
  function renderVmCard() {
    const box = $('vm-live'), o = vmOverview;
    if (o === undefined) { box.replaceChildren(el('span', { className:'muted' }, 'Not available: the app\'s server is not running')); return; }
    if (o === null) return;
    if (access && !access.vm.ready) { box.replaceChildren(needsLine(access.vm)); return; }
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
    if (!vms.length && !o.demo) box.replaceChildren(el('span', {}, 'No VMs yet: add them from Navify or a kubeconfig'));
  }
  function renderSyncCard() {
    const box = $('sync-live');
    if (!access) { box.replaceChildren(el('span', { className:'muted' }, 'Not available: the app\'s server is not running')); return; }
    const a = access.sync;
    if (a.available === false) { box.replaceChildren(el('span', { className:'muted' }, 'Not installed: the test-case-sync folder is missing')); return; }
    if (!a.ready) { box.replaceChildren(needsLine(a)); return; }
    const c = state.creds, azdo = c && c.azure_devops, code = c && c.codebase;
    const pick = (v, f) => v && (v[f] || v.defaults[f]);
    box.replaceChildren(
      el('span', { className:'dot', style:'--c:var(--healthy)' }, 'Ready'),
      azdo ? el('span', { className:'muted' }, 'Azure DevOps ' + pick(azdo, 'project')) : null,
      code ? el('span', { className:'muted' }, 'codebase ' + pick(code, 'repo') + '@' + pick(code, 'branch')) : null,
    );
  }
  function renderToolCards() { renderVmCard(); renderSyncCard(); }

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
  // Navify has its own endpoints in the VM Dashboard (the token renews kubeconfigs); the rest go to /api/credentials,
  // whose fields are these (the backend's credentials.SPEC; addresses and names default to the team's own).
  const PAT_LINK = 'https://dev.azure.com/diaitads/_usersSettings/tokens';
  const SERVICES = [
    { id:'azure_devops', name:'Azure DevOps', use:'Test Case Sync: the pipeline runs, their Allure results and logs, and the codebase.',
      fields:[
        { name:'url', label:'Organization URL', type:'url' },
        { name:'project', label:'Project' },
        { name:'secret', label:'Personal access token', secret:true,
          help:['Scopes: Build, Code and Test Management, all Read. ', el('a', { href:PAT_LINK, target:'_blank', rel:'noopener' }, 'Create one')] },
      ] },
    { id:'retina', name:'Retina', use:'Test Case Sync: the test runs the pipelines uploaded to Retina.',
      fields:[
        { name:'url', label:'Retina API address', type:'url' },
        { name:'user', label:'User name' },
        { name:'secret', label:'Password', secret:true },
        { name:'token', label:'CB_AUTH_TOKEN (instead of user name and password)', secret:true, more:true },
        { name:'cf_token', label:'CF_Authorization cookie (only when Retina is behind Cloudflare Access)', secret:true, more:true,
          help:'Log in to Retina in the browser, then DevTools › Application › Cookies › CF_Authorization. It expires: paste a new one when Retina asks for it.' },
      ] },
    { id:'codebase', name:'Codebase', use:'Test Case Sync: the test cases on the branch, read from Azure DevOps with its token above.',
      fields:[ { name:'repo', label:'Repository' }, { name:'branch', label:'Branch' }, { name:'path', label:'Test folder' } ] },
  ];
  let state = { navify:null, creds:null, offline:false };

  function field(label, attrs, help) {
    const input = el('input', { autocomplete:'off', ...attrs });
    return [el('label', { className:'field' }, label, input, help ? el('span', { className:'field-help' }, help) : null), input];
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
  const msgOf = id => document.querySelector(`[data-conn="${id}"] .conn-msg`) || el('span');

  // A connection that works shows only its name, what it is connected to, and Change; Change opens its form again.
  const editing = new Set(); // ids of working connections opened with Change
  const host = url => { try { const u = new URL(url); return u.host + u.pathname.replace(/\/$/, ''); } catch { return url || ''; } };
  function compact(id, name, p, detail) {
    const m = message(), change = el('button', { className:'btn', type:'button' }, 'Change');
    change.onclick = () => {
      editing.add(id); renderConnections();
      const input = document.querySelector(`[data-conn="${id}"] input:not([disabled])`); if (input) input.focus();
    };
    if (state.offline) change.disabled = true;
    return el('article', { className:'conn compact' },
      el('div', { className:'conn-head' }, el('h3', {}, name), p),
      detail ? el('p', { className:'conn-detail' }, detail) : null,
      el('div', { className:'conn-actions' }, change, m));
  }
  /** In an opened form of a working connection: closes it again without changing anything. */
  function cancelButton(id, working) {
    const b = el('button', { className:'btn link', type:'button', hidden:!(working && editing.has(id)) }, 'Cancel');
    b.onclick = () => { editing.delete(id); renderConnections(); };
    return b;
  }

  /** After a connection changed: the tools using it load again with it, and the tabs open or lock. */
  async function changed(id) {
    const tab = USES[id], frame = tab && document.querySelector(`.panel[data-panel="${tab}"]`);
    if (frame) frame.replaceChildren();
    await refreshConnections();
    await refreshAccess();
  }

  function navifyCard() {
    const s = state.navify, tok = s && s.token || { state:'none' };
    const left = tok.expires_at ? Date.parse(tok.expires_at) - Date.now() : NaN;
    const p = !s ? pill('Unknown') : tok.state === 'ok' ? pill(left > 0 && left < 864e5 ? 'Expires in ' + Math.ceil(left / 36e5) + ' h' : 'Connected', left > 0 && left < 864e5 ? 'warn' : 'ok')
      : tok.state === 'expired' ? pill('Expired', 'bad') : tok.state === 'unchecked' ? pill('Saved', 'warn') : pill('Not connected');
    const working = tok.state === 'ok';
    if (working && !editing.has('navify'))
      return compact('navify', 'Navify', p, [host(s.api_url), tok.checked_at ? 'checked ' + ago(tok.checked_at) : null].filter(Boolean).join(' · '));
    const [box, input] = field(tok.state === 'none' ? 'Control Plane API token' : 'New token (replaces the saved one)', { type:'password', placeholder:'na-cpapi-…' },
      'Navify Control Plane Console › Tokens › Create Token.');
    const m = message(), save = el('button', { className:'btn primary', type:'button' }, 'Connect'), remove = el('button', { className:'btn link', type:'button' }, 'Remove');
    const available = s && s.available;
    if (!available) { input.disabled = save.disabled = remove.disabled = true; say(m, s ? 'Not needed with demo data.' : ''); }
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
          input.value = ''; editing.delete('navify'); await changed('navify');
          say(msgOf('navify'), 'Connected · ' + n + (n === 1 ? ' VM' : ' VMs') + ' available to add in VM Dashboard › Add VM.');
        } catch (e) {
          if (e.status === 401 || e.status === 403) { // a new token Navify refuses is not kept (likely a typo)
            await call('POST', '/api/navify/token', { token:null }).catch(() => {});
            await changed('navify');
            say(msgOf('navify'), 'Navify refused this token: ' + e.message, true);
          } else { input.value = ''; await changed('navify'); say(msgOf('navify'), 'Saved, but Navify could not be reached: ' + e.message, true); }
        }
      } catch (e) { say(m, e.message, true); }
    });
    remove.onclick = () => busy([save, remove], async () => {
      if (!confirm('Remove the Navify token from this computer? The VM Dashboard stays locked until a new one is connected.')) return;
      try { await call('POST', '/api/navify/token', { token:null }); await changed('navify'); } catch (e) { say(m, e.message, true); }
    });
    input.onkeydown = e => { if (e.key === 'Enter') save.click(); };
    return card('Navify', 'VM Dashboard: needed to open it. Lists the VMs to add and renews their kubeconfigs.', p, [box], [save, cancelButton('navify', working), remove], m);
  }

  function credPill(svc, v) {
    const check = v.check;
    if (svc.id === 'codebase') return v.saved_at ? pill('Saved', 'ok') : pill('Defaults');
    if (!v.complete) return v.saved_at ? pill('Incomplete', 'warn') : pill('Not connected');
    if (!check) return pill('Saved', 'warn');
    return check.state === 'ok' ? pill('Connected', 'ok') : check.state === 'rejected' ? pill('Refused', 'bad') : pill('Not checked', 'warn');
  }

  /** One line saying what a working connection is connected to. */
  function credDetail(svc, v) {
    const val = f => v[f] || (v.defaults && v.defaults[f]) || '';
    if (svc.id === 'azure_devops') return host(val('url')) + ' · ' + val('project');
    if (svc.id === 'retina') return (v.user && v.secret_set ? v.user : 'CB_AUTH_TOKEN') + ' @ ' + host(val('url')) + (v.cf_token_set ? ' · Cloudflare cookie saved' : '');
    return val('repo') + '@' + val('branch') + ' ' + val('path') + (v.saved_at ? '' : ' (defaults)');
  }
  // working: the service accepted it (the codebase has nothing to check: its defaults or saved values will do)
  const credWorking = (svc, v) => svc.id === 'codebase' ? !!state.creds : !!(v.complete && v.check && v.check.state === 'ok');

  function credCard(svc) {
    const v = state.creds && state.creds[svc.id] || { defaults:{} };
    const working = credWorking(svc, v);
    if (working && !editing.has(svc.id)) return compact(svc.id, svc.name, credPill(svc, v), credDetail(svc, v));
    const inputs = {}, main = [], more = [];
    for (const f of svc.fields) {
      const saved = f.secret && v[f.name + '_set'];
      const [box, input] = f.secret
        ? field(f.label + (saved ? ' (saved)' : ''), { type:'password', placeholder:saved ? '••••••••  leave empty to keep' : '' }, f.help)
        : field(f.label, { type:f.type || 'text', value:v[f.name] || (v.defaults && v.defaults[f.name]) || '' }, f.help);
      inputs[f.name] = input;
      (f.more ? more : main).push(box);
    }
    if (more.length) {
      const anySaved = svc.fields.some(f => f.more && v[f.name + '_set']);
      main.push(el('details', { className:'more', open:anySaved }, el('summary', {}, 'More options' + (anySaved ? ' (in use)' : '')), ...more));
    }
    const m = message(), save = el('button', { className:'btn primary', type:'button' }, 'Save');
    const recheck = el('button', { className:'btn', type:'button', hidden:!(v.complete && svc.id !== 'codebase') }, 'Check again');
    const remove = el('button', { className:'btn link', type:'button', hidden:!v.saved_at }, 'Remove');
    const buttons = [save, recheck, cancelButton(svc.id, working), remove];
    if (v.check && v.check.state !== 'ok') say(m, v.check.message, v.check.state === 'rejected');
    else if (v.check) say(m, 'Checked ' + ago(v.check.checked_at));
    else if (v.saved_at) say(m, 'Saved ' + ago(v.saved_at));
    if (state.offline) [...Object.values(inputs), ...buttons].forEach(x => { x.disabled = true; });
    const report = view => { // what the service said to the saved values
      const c = view.check, mm = msgOf(svc.id);
      if (c) say(mm, c.state === 'ok' ? 'Connected: ' + svc.name + ' accepted it.' : c.message, c.state === 'rejected');
      else if (svc.id !== 'codebase' && !view.complete) say(mm, svc.id === 'retina' ? 'Saved. Add the user name and password (or a CB_AUTH_TOKEN) to connect.' : 'Saved. Add the token to connect.', true);
      else say(mm, 'Saved.');
    };
    save.onclick = () => busy(buttons, async () => {
      const body = {};
      for (const f of svc.fields) {
        const val = inputs[f.name].value;
        if (f.secret) { if (val) body[f.name] = val; } // empty: keep the saved one
        else body[f.name] = val.trim(); // empty: back to the default
      }
      if (svc.id !== 'codebase') say(m, 'Checking with ' + svc.name + '…');
      try {
        const view = await call('PUT', '/api/credentials/' + svc.id, body);
        if (credWorking(svc, view)) editing.delete(svc.id); // accepted: back to the short card
        await changed(svc.id); report(view);
      }
      catch (e) { say(m, e.message, true); }
    });
    recheck.onclick = () => busy(buttons, async () => {
      say(m, 'Checking with ' + svc.name + '…');
      try { const view = await call('POST', '/api/credentials/' + svc.id + '/check', {}); await changed(svc.id); report(view); }
      catch (e) { say(m, e.message, true); }
    });
    remove.onclick = () => busy(buttons, async () => {
      if (!confirm('Remove the saved ' + svc.name + ' details from this computer?' + (svc.id === 'codebase' ? '' : ' Test Case Sync stays locked until they are entered again.'))) return;
      try { await call('DELETE', '/api/credentials/' + svc.id); editing.delete(svc.id); await changed(svc.id); } catch (e) { say(m, e.message, true); }
    });
    Object.values(inputs).forEach(x => { x.onkeydown = e => { if (e.key === 'Enter') save.click(); }; });
    return card(svc.name, svc.use, credPill(svc, v), main, buttons, m);
  }

  function renderConnections() {
    const navify = navifyCard(); navify.dataset.conn = 'navify';
    $('connections').replaceChildren(navify, ...SERVICES.map(s => { const c = credCard(s); c.dataset.conn = s.id; return c; }));
    $('offline').hidden = !state.offline;
    const c = state.creds || {};
    const done = [state.navify && state.navify.token && state.navify.token.state === 'ok',
      ...['azure_devops', 'retina'].map(id => c[id] && c[id].complete && c[id].check && c[id].check.state === 'ok')].filter(Boolean).length;
    $('conn-summary').textContent = state.offline ? '' : done + ' of 3 connected';
    if (scrollTo) { // came from a locked tab: show the card to fill in
      const target = document.querySelector(`[data-conn="${scrollTo}"]`);
      scrollTo = null;
      if (target) {
        target.scrollIntoView({ behavior:'smooth', block:'center' });
        target.classList.add('flash'); setTimeout(() => target.classList.remove('flash'), 1600);
        const input = target.querySelector('input:not([disabled])'); if (input) input.focus({ preventScroll:true });
      }
    }
  }
  async function refreshConnections() {
    const [navify, creds] = await Promise.allSettled([call('GET', '/api/navify/status'), call('GET', '/api/credentials')]);
    state = { navify:navify.value || null, creds:creds.value || null, offline:creds.status === 'rejected' };
    renderConnections();
  }

  let lastHome = 0;
  function refreshHome() {
    if (Date.now() - lastHome < 2000) { if (scrollTo) renderConnections(); return; }
    lastHome = Date.now();
    loadVmSummary(); loadOfficeSummary();
    refreshConnections().then(refreshAccess);
  }
  setInterval(() => { if (!$('panel-home').hidden) { lastHome = 0; loadVmSummary(); refreshAccess(); } }, 60000);
  // which tabs are open is known before the first one is shown (a link straight to #sync must not flash the tool)
  refreshAccess().finally(showTab);
})();
