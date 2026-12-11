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

  /* ---------- addresses: #<tab>, and for the VM Dashboard #vm/<its page> (its own #/<page>, e.g. #vm/vm/<cluster>/<node>) ---------- */
  // /vm/ and /sync/ opened on their own come here too, at the same page; old dashboard links (/#/vm/...) as well
  if (location.hash.startsWith('#/')) history.replaceState(null, '', '#vm' + (location.hash.length > 2 ? location.hash.slice(1) : ''));
  const ALIAS = { settings:'connections' }; // #settings is the Settings tab (its panel was first called Connections)
  const route = () => {
    const h = location.hash.slice(1), i = h.indexOf('/'), tab = i < 0 ? h : h.slice(0, i);
    return { tab:ALIAS[tab] || tab, page:i < 0 ? '' : h.slice(i) }; // page: "/vm/x/y", the VM Dashboard's "#/vm/x/y"
  };
  const vmHash = page => '#' + (page || '/');

  /* ---------- which tools may open ---------- */
  const TABS = ['home', 'vm', 'sync', 'office', 'connections'];
  const GATED = { vm:'VM Dashboard', sync:'Test Case Sync' }; // tab -> name; the others need no connection
  // which connections each gated tool uses: when one changes, the tool's frame is loaded again with it
  const USES = { navify:'vm', azure_devops:'sync', retina:'sync' };
  let access = null; // GET /api/tools; null: not known (yet), or the server is not running
  let wantStep = null; // a connection to show in the setup guide once the Home tab has drawn it (from a locked tab)

  async function refreshAccess() {
    try { access = await call('GET', '/api/tools'); } catch { access = null; }
    document.querySelectorAll('.tab').forEach(a => {
      const t = a.dataset.tab, locked = !!GATED[t] && !(access && access[t] && access[t].ready);
      a.classList.toggle('locked', locked);
      if (locked) a.title = GATED[t] + (access ? ': connect ' + (access[t].needs.map(n => n.name).join(' and ') || 'it') + ' first (Home has a setup guide)' : ': the app\'s server is not running');
      else a.removeAttribute('title');
    });
    renderToolCards();
    if (setup.open && setup.step === STEPS.length) renderSetup(); // the guide's last page: which tools open now
    return access;
  }
  const isOpen = tab => !GATED[tab] || !!(access && access[tab] && access[tab].ready);

  /* ---------- tabs ---------- */
  function showTab() {
    const r = route(), tab = TABS.includes(r.tab) ? r.tab : 'home';
    const open = isOpen(tab);
    document.querySelectorAll('.tab').forEach(a => {
      const on = a.dataset.tab === tab;
      a.classList.toggle('active', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    document.querySelectorAll('.panel[data-panel]').forEach(p => {
      const on = p.dataset.panel === tab && open;
      p.hidden = !on;
      if (!on || !p.dataset.src) return;
      const frame = p.firstElementChild;
      if (!frame) p.append(frameFor(p, tab === 'vm' && r.page ? p.dataset.src + vmHash(r.page) : p.dataset.src));
      else if (tab === 'vm') {
        try {
          const win = frame.contentWindow;
          if (r.page && win.location.hash !== vmHash(r.page)) win.location.hash = vmHash(r.page); // a link to one of its pages
          else if (!r.page && win.location.hash.length > 2) history.replaceState(null, '', '#vm' + win.location.hash.slice(1)); // back to the tab: show where it is
        } catch {}
      }
    });
    $('panel-locked').hidden = open;
    if (!open) renderLocked(tab);
    const panel = document.querySelector(`.panel[data-panel="${tab}"]`);
    document.title = panel && panel.dataset.title ? 'UltraCU · ' + panel.dataset.title : 'UltraCU';
    if (tab === 'home' || tab === 'connections') refreshHome();
  }
  /** A tool's frame. The VM Dashboard's page is kept in the address (#vm/...), so a reload or a bookmark opens it again. */
  function frameFor(panel, src) {
    const frame = el('iframe', { src, title:panel.dataset.title });
    if (panel.dataset.panel === 'vm') frame.addEventListener('load', () => {
      let win; try { win = frame.contentWindow; win.location.hash; } catch { return; }
      const follow = () => {
        if (route().tab !== 'vm') return;
        const h = win.location.hash, page = h.startsWith('#/') && h.length > 2 ? h.slice(1) : '';
        if (location.hash !== '#vm' + page) history.replaceState(null, '', '#vm' + page); // no hashchange here: no loop
      };
      win.addEventListener('hashchange', follow);
      follow();
    });
    return frame;
  }

  // a locked tab is checked again when it is opened (the connection may have been fixed in the meantime)
  addEventListener('hashchange', () => {
    showTab();
    const tab = route().tab;
    if (GATED[tab] && !isOpen(tab)) refreshAccess().then(() => { if (route().tab === tab && isOpen(tab)) showTab(); });
  });

  function renderLocked(tab) {
    const a = access && access[tab];
    $('locked-title').textContent = GATED[tab] + (a && a.needs.length ? ' needs ' + a.needs.map(n => n.name).join(' and ') : ' is not available');
    $('locked-text').textContent = !access
      ? 'The app\'s server is not running. Start it with start.bat (Mac: ./start.command) and open http://127.0.0.1:8000.'
      : a.available === false ? 'The test-case-sync folder is missing next to vm-dashboard.'
      : 'Connect ' + (a.needs.length > 1 ? 'them' : 'it') + ' once: the setup guide on Home says where to get ' + (a.needs.length > 1 ? 'each' : 'it') + '. The connection is saved on this computer and ' + GATED[tab] + ' opens here as soon as it works.';
    $('locked-needs').replaceChildren(...(a ? a.needs : []).map(n => el('li', {}, el('b', {}, n.name), ': ' + n.why)));
    const first = a && a.needs[0];
    $('locked-go').hidden = !first;
    $('locked-go').onclick = () => { wantStep = first && first.id; };
  }

  /* ---------- appearance: one theme for every tab (Settings › Appearance) ---------- */
  // Stored as the VM Dashboard always stored it ("theme": "system" | "light" | "dark", as JSON), so every tool reads the
  // same value when it opens; the tools already open in their frames hear the change (a storage event) and switch at once.
  const THEMES = [
    ['system', 'Follow system', 'Matches your Windows setting'],
    ['light', 'Light', 'Light background, dark text'],
    ['dark', 'Dark', 'Dark background, light text'],
  ];
  const THEME_ICON = {
    system:'<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
    light:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    dark:'<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  };
  const readTheme = () => { try { const t = JSON.parse(localStorage.getItem('theme')); return t === 'light' || t === 'dark' ? t : 'system'; } catch { return 'system'; } };
  function applyTheme(t) {
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
    else document.documentElement.removeAttribute('data-theme');
  }
  function setTheme(t) {
    try { localStorage.setItem('theme', JSON.stringify(t)); } catch {} // the frames are told by the storage event
    applyTheme(t); renderThemes();
  }
  function renderThemes() {
    const now = readTheme();
    $('theme-options').replaceChildren(...THEMES.map(([id, name, hint]) => {
      const b = el('button', { type:'button', className:'theme-option' + (id === now ? ' selected' : ''), role:'radio' }, '');
      b.setAttribute('aria-checked', String(id === now));
      b.innerHTML = `<span class="theme-preview preview-${id}" aria-hidden="true"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${THEME_ICON[id]}</svg></span>`;
      b.append(el('span', { className:'theme-text' }, el('strong', {}, name), el('span', { className:'muted' }, hint)));
      b.onclick = () => setTheme(id);
      return b;
    }));
  }
  // chosen in another window of the app: follow it here too
  addEventListener('storage', e => { if (e.key === 'theme') { applyTheme(readTheme()); renderThemes(); } });
  renderThemes();

  /* ---------- tool summaries ---------- */
  const ago = iso => {
    if (!iso) return 'not yet';
    const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
    return m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.round(m / 60) + ' h ago' : Math.round(m / 1440) + ' d ago';
  };
  const needsLine = a => el('span', { className:'dot', style:'--c:var(--warning)' }, 'Connect ' + a.needs.map(n => n.name).join(' and ') + ' to open it');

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
    const c = state.creds, azdo = c && c.azure_devops;
    const pick = (v, f) => v && (v[f] || v.defaults[f]);
    box.replaceChildren(
      el('span', { className:'dot', style:'--c:var(--healthy)' }, 'Ready'),
      azdo ? el('span', { className:'muted' }, 'Azure DevOps ' + pick(azdo, 'project')) : null,
    );
  }
  function renderToolCards() { renderVmCard(); renderSyncCard(); }

  async function loadOfficeSummary() {
    const box = $('office-live');
    try { // demo data until the office has its backend: the agents and rooms it shows
      const d = await (await fetch('/office/demo-data.json', { cache:'no-store' })).json();
      const agents = (d.agents || []).filter(a => a.id !== 'ceo'), rooms = new Set(agents.map(a => a.room));
      const ai = await call('GET', '/api/ai/providers').catch(() => null);
      const keys = ai ? ['anthropic', 'gemini', 'openai'].filter(k => ai[k].ready).length : 0;
      const models = !ai ? null
        : ai.copilot.ready ? el('span', { className:'dot', style:'--c:var(--healthy)' }, 'Models: Copilot' + (keys ? ' + ' + keys + ' API key' + (keys > 1 ? 's' : '') : ''))
        : keys ? el('span', { className:'dot', style:'--c:var(--healthy)' }, 'Models: ' + keys + ' API key' + (keys > 1 ? 's' : ''))
        : el('span', { className:'dot', style:'--c:var(--warning)' }, 'Connect a model under Settings');
      box.replaceChildren(el('span', {}, agents.length + ' agents in ' + rooms.size + ' rooms'), models, el('span', { className:'muted' }, 'demo data'));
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
  ];
  // The Agent Office's models (shown under "AI models"): GitHub Copilot has its own card (githubCard), the keys these
  const AI_SERVICES = [
    { id:'anthropic', name:'Anthropic (Claude)', use:'Fallback for Claude models, when Copilot cannot be used.',
      fields:[ { name:'secret', label:'API key', secret:true, help:'Anthropic Console › API keys (sk-ant-…).' } ] },
    { id:'gemini', name:'Google (Gemini)', use:'Fallback for Gemini models, when Copilot cannot be used.',
      fields:[ { name:'secret', label:'API key', secret:true, help:'Google AI Studio › Get API key.' } ] },
    { id:'openai', name:'OpenAI (ChatGPT)', use:'Fallback for GPT models, when Copilot cannot be used.',
      fields:[ { name:'secret', label:'API key', secret:true, help:'OpenAI Platform › API keys (sk-…).' } ] },
  ];
  let state = { navify:null, creds:null, cf:null, gh:null, offline:false };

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
    if (!v.complete) return v.saved_at ? pill('Incomplete', 'warn') : pill('Not connected');
    if (!check) return pill('Saved', 'warn');
    if (svc.id === 'retina' && check.state === 'ok' && cfExpired()) return pill('Sign-in expired', 'bad');
    return check.state === 'ok' ? pill('Connected', 'ok') : check.state === 'rejected' ? pill('Refused', 'bad') : pill('Not checked', 'warn');
  }

  /** One line saying what a working connection is connected to. */
  function credDetail(svc, v) {
    const val = f => v[f] || (v.defaults && v.defaults[f]) || '';
    if (svc.id === 'azure_devops') return host(val('url')) + ' · ' + val('project');
    const cf = state.cf;
    if (svc.id === 'retina') return (v.user && v.secret_set ? v.user : 'CB_AUTH_TOKEN') + ' @ ' + host(val('url'))
      + (v.cf_token_set ? ' · Cloudflare cookie saved' : cf && cf.in_use && cf.signed_in ? ' · signed in to Cloudflare' + (cf.expires_at ? ' until ' + new Date(cf.expires_at).toLocaleTimeString([], { hour:'2-digit', minute:'2-digit' }) : '') : '');
    return 'API key saved' + (v.check && v.check.checked_at ? ' · checked ' + ago(v.check.checked_at) : '');
  }
  // working: the service accepted it
  const cfExpired = () => !!(state.cf && state.cf.in_use && !state.cf.signed_in);
  const credWorking = (svc, v) => !!(v.complete && v.check && v.check.state === 'ok') && !(svc.id === 'retina' && cfExpired());

  /** Retina behind Cloudflare Access: sign in with cloudflared (the browser opens once) instead of pasting the cookie. */
  function cloudflareBlock(v) {
    const cf = state.cf;
    const asked = (v.check && /cloudflare/i.test(v.check.message || '')) || (cf && cf.in_use);
    if (!cf || v.cf_token_set || !asked) return null;
    const m = el('span', { className:'conn-msg', role:'status' });
    const box = el('div', { className:'cf' }, el('div', { className:'cf-head' }, 'Cloudflare Access'));
    if (!cf.available) {
      box.append(el('p', { className:'field-help' }, 'Retina is behind Cloudflare. To sign in from here instead of pasting the cookie, install cloudflared once: ',
        el('code', {}, cf.install), ', then reload this page. Until then, paste the cookie under More options.'));
      return box;
    }
    const signIn = el('button', { className:'btn primary', type:'button' }, cfExpired() ? 'Sign in again' : 'Sign in with Cloudflare');
    if (cfExpired()) say(m, 'The Cloudflare sign-in has expired.', true);
    else say(m, 'Opens your browser to sign in to ' + host(cf.app) + ' once; the token is then renewed here by itself.');
    const follow = async () => { // the sign-in finishes in the browser: follow it until cloudflared has the token
      for (;;) {
        const st = await call('GET', '/api/cloudflare/status').catch(() => null);
        const login = st && st.login;
        if (!login || login.state !== 'running') {
          await changed('retina');
          const mm = document.querySelector('[data-conn="retina"] .cf .conn-msg') || msgOf('retina');
          if (login && login.state === 'failed') say(mm, login.message, true);
          else if (login) say(msgOf('retina'), 'Signed in to Cloudflare. Retina was checked again.');
          return;
        }
        say(m, '');
        m.replaceChildren(login.message || 'Finish signing in in the browser.',
          login.url ? el('span', {}, ' ', el('a', { href:login.url, target:'_blank', rel:'noopener' }, 'Open the sign-in page')) : '');
        await new Promise(r => setTimeout(r, 1500));
      }
    };
    signIn.onclick = () => busy([signIn], async () => {
      try { await call('POST', '/api/cloudflare/login', {}); await follow(); } catch (e) { say(m, e.message, true); }
    });
    if (cf.login && cf.login.state === 'running') { signIn.disabled = true; follow(); }
    box.append(el('div', { className:'conn-actions' }, signIn, m));
    return box;
  }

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
    if (svc.id === 'retina') { const cf = cloudflareBlock(v); if (cf) main.push(cf); }
    if (more.length) {
      const anySaved = svc.fields.some(f => f.more && v[f.name + '_set']);
      main.push(el('details', { className:'more', open:anySaved }, el('summary', {}, 'More options' + (anySaved ? ' (in use)' : '')), ...more));
    }
    const m = message(), save = el('button', { className:'btn primary', type:'button' }, 'Save');
    const recheck = el('button', { className:'btn', type:'button', hidden:!v.complete }, 'Check again');
    const remove = el('button', { className:'btn link', type:'button', hidden:!v.saved_at }, 'Remove');
    const buttons = [save, recheck, cancelButton(svc.id, working), remove];
    if (v.check && v.check.state !== 'ok') say(m, v.check.message, v.check.state === 'rejected');
    else if (v.check) say(m, 'Checked ' + ago(v.check.checked_at));
    else if (v.saved_at) say(m, 'Saved ' + ago(v.saved_at));
    if (state.offline) [...Object.values(inputs), ...buttons].forEach(x => { x.disabled = true; });
    const report = view => { // what the service said to the saved values
      const c = view.check, mm = msgOf(svc.id);
      if (c) say(mm, c.state === 'ok' ? 'Connected: ' + svc.name + ' accepted it.' : c.message, c.state === 'rejected');
      else if (!view.complete) say(mm, svc.id === 'retina' ? 'Saved. Add the user name and password (or a CB_AUTH_TOKEN) to connect.' : 'Saved. Add the token to connect.', true);
      else say(mm, 'Saved.');
    };
    save.onclick = () => busy(buttons, async () => {
      const body = {};
      for (const f of svc.fields) {
        const val = inputs[f.name].value;
        if (f.secret) { if (val) body[f.name] = val; } // empty: keep the saved one
        else body[f.name] = val.trim(); // empty: back to the default
      }
      say(m, 'Checking with ' + svc.name + '…');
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
      if (!confirm('Remove the saved ' + svc.name + ' details from this computer?' + (svc.id === 'azure_devops' || svc.id === 'retina' ? ' Test Case Sync stays locked until they are entered again.' : ''))) return;
      try { await call('DELETE', '/api/credentials/' + svc.id); editing.delete(svc.id); await changed(svc.id); } catch (e) { say(m, e.message, true); }
    });
    Object.values(inputs).forEach(x => { x.onkeydown = e => { if (e.key === 'Enter') save.click(); }; });
    return card(svc.name, svc.use, credPill(svc, v), main, buttons, m);
  }

  /** GitHub Copilot: "Sign in with GitHub" (the GitHub CLI keeps the token), or a fine-grained token pasted here. */
  function githubCard() {
    const v = state.creds && state.creds.github || { defaults:{} }, gs = state.gh;
    const working = !!(v.complete && v.check && v.check.state === 'ok');
    const p = credPill({ id:'github' }, v);
    const how = v.secret_set ? 'personal access token' : v.method === 'gh' ? 'signed in with the GitHub CLI' : '';
    if (working && !editing.has('github')) return compact('github', 'GitHub Copilot', p, (v.login ? '@' + v.login : 'Connected') + (how ? ' · ' + how : ''));

    const signBox = el('div', { className:'cf' }, el('div', { className:'cf-head' }, 'Sign in with GitHub'));
    if (!gs || !gs.available) {
      signBox.append(el('p', { className:'field-help' }, 'Uses the GitHub CLI, which keeps the sign-in on this computer. Install it once: ',
        el('code', {}, gs ? gs.install : 'winget install --id GitHub.cli'), ', then reload this page.'));
    } else {
      const sm = el('span', { className:'conn-msg', role:'status' });
      const signIn = el('button', { className:'btn primary', type:'button' }, v.method === 'gh' ? 'Sign in again' : 'Sign in with GitHub');
      const codeBox = el('div', { className:'gh-code', hidden:true });
      say(sm, 'Your browser opens GitHub; you type a one-time code shown here.');
      const follow = async () => {
        for (;;) {
          const st = await call('GET', '/api/github/status').catch(() => null), si = st && st.sign_in;
          if (!si || si.state !== 'running') {
            if (si && si.state === 'done') editing.delete('github');
            await refreshConnections();
            if (si && si.state === 'failed') say(document.querySelector('[data-conn="github"] .cf .conn-msg') || msgOf('github'), si.message, true);
            else if (si) say(msgOf('github'), 'Signed in to GitHub. Copilot was checked.');
            loadOfficeSummary();
            return;
          }
          say(sm, si.message || 'Waiting for GitHub…');
          if (si.code) {
            codeBox.hidden = false;
            const copy = el('button', { className:'btn', type:'button' }, 'Copy');
            copy.onclick = () => navigator.clipboard && navigator.clipboard.writeText(si.code).then(() => { copy.textContent = 'Copied'; });
            codeBox.replaceChildren(el('b', { className:'code' }, si.code), copy,
              el('a', { className:'btn link', href:si.url, target:'_blank', rel:'noopener' }, 'Open ' + si.url.replace('https://', '')));
          }
          await new Promise(r => setTimeout(r, 1500));
        }
      };
      signIn.onclick = () => busy([signIn], async () => {
        try { await call('POST', '/api/github/login', {}); await follow(); } catch (e) { say(sm, e.message, true); }
      });
      if (gs.sign_in && gs.sign_in.state === 'running') { signIn.disabled = true; follow(); }
      signBox.append(codeBox, el('div', { className:'conn-actions' }, signIn, sm));
    }

    const [tokBox, input] = field('Or a fine-grained personal access token' + (v.secret_set ? ' (saved)' : ''),
      { type:'password', placeholder:v.secret_set ? '••••••••  leave empty to keep' : 'github_pat_…' },
      'GitHub › Settings › Developer settings › Fine-grained tokens, with the Copilot Requests permission (Permissions › Account). Classic ghp_ tokens do not work with Copilot.');
    const m = message(), save = el('button', { className:'btn primary', type:'button' }, 'Save');
    const recheck = el('button', { className:'btn', type:'button', hidden:!v.complete }, 'Check again');
    const remove = el('button', { className:'btn link', type:'button', hidden:!v.saved_at }, 'Remove');
    const buttons = [save, recheck, cancelButton('github', working), remove];
    if (v.check && v.check.state !== 'ok') say(m, v.check.message, v.check.state === 'rejected');
    if (state.offline) [input, ...buttons].forEach(x => { x.disabled = true; });
    const report = view => { const c = view.check; if (c) say(msgOf('github'), c.state === 'ok' ? c.message + '.' : c.message, c.state === 'rejected'); };
    save.onclick = () => busy(buttons, async () => {
      if (!input.value) { input.focus(); return; }
      say(m, 'Checking with GitHub…');
      try {
        const view = await call('PUT', '/api/credentials/github', { secret:input.value });
        if (view.check && view.check.state === 'ok') editing.delete('github');
        await refreshConnections(); report(view); loadOfficeSummary();
      } catch (e) { say(m, e.message, true); }
    });
    recheck.onclick = () => busy(buttons, async () => {
      say(m, 'Checking with GitHub…');
      try { const view = await call('POST', '/api/credentials/github/check', {}); await refreshConnections(); report(view); } catch (e) { say(m, e.message, true); }
    });
    remove.onclick = () => busy(buttons, async () => {
      if (!confirm('Forget the GitHub Copilot connection here? (A GitHub CLI sign-in stays in the GitHub CLI: sign out there with gh auth logout.)')) return;
      try { await call('DELETE', '/api/credentials/github'); editing.delete('github'); await refreshConnections(); loadOfficeSummary(); } catch (e) { say(m, e.message, true); }
    });
    input.onkeydown = e => { if (e.key === 'Enter') save.click(); };
    return card('GitHub Copilot', 'Agent Office: Claude, Gemini and GPT models through your Copilot licence.', p, [signBox, tokBox], buttons, m);
  }

  /* ---------- first-time setup: one connection at a time, each with where to get it ---------- */
  // Reuses the cards above (same saving and checking); the regular sections are hidden while it is open.
  const SETUP_KEY = 'setup-closed'; // once closed, the guide no longer opens by itself (the banner and "Step-by-step guide" do)
  const setupClosed = () => { try { return localStorage.getItem(SETUP_KEY) === '1'; } catch { return false; } };
  const setup = { open:false, step:0, decided:false, focus:false };
  const b = text => el('b', {}, text), code = text => el('code', {}, text);
  const ext = (href, text) => el('a', { href, target:'_blank', rel:'noopener' }, text);
  const retinaWeb = () => { // the Retina web page, from the API address
    const v = state.creds && state.creds.retina, url = v && (v.url || v.defaults.url);
    try { return new URL(url).origin; } catch { return null; }
  };
  const STEPS = [
    { id:'navify', name:'Navify', opens:'VM Dashboard',
      why:'Opens the VM Dashboard. It lists the team\'s VMs you can add, and keeps their kubeconfigs renewed so you never download one by hand.',
      how:() => [
        ['Open the ', b('Navify Control Plane Console'), ' in your browser and sign in.'],
        ['Go to ', b('Tokens'), ' and click ', b('Create Token'), '.'],
        ['Copy the token. It starts with ', code('na-cpapi-'), '.'],
        ['Paste it here and click ', b('Connect'), '. Navify is asked for your VMs straight away.'],
      ],
      note:'When the token expires, the Home page says so: create a new one the same way.',
      card:navifyCard },
    { id:'azure_devops', name:'Azure DevOps', opens:'Test Case Sync',
      why:'Test Case Sync reads the pipeline runs, their Allure results and logs, and the codebase from Azure DevOps.',
      how:() => [
        ['Open ', ext(PAT_LINK, 'Azure DevOps › User settings › Personal access tokens'), '.'],
        ['Click ', b('New Token'), '. Give it a name (e.g. UltraCU), choose the organization ', b('diaitads'), ', and pick an expiry date.'],
        ['Under Scopes choose ', b('Custom defined'), ' and tick ', b('Build: Read'), ', ', b('Code: Read'), ' and ', b('Test Management: Read'), '. If one is not listed, click ', b('Show all scopes'), '.'],
        ['Click ', b('Create'), ' and copy the token right away: Azure DevOps shows it only once.'],
        ['Paste it here and click ', b('Save'), '.'],
      ],
      note:'The organization URL and project are already filled in for the team. Change them only if yours differ.',
      card:() => credCard(SERVICES[0]) },
    { id:'retina', name:'Retina', opens:'Test Case Sync',
      why:'Test Case Sync compares the pipelines\' results with the test runs uploaded to Retina.',
      how:() => {
        const web = retinaWeb();
        return [
          ['Enter the user name and password you sign in to ', web ? ext(web, 'Retina') : 'Retina', ' with, and click ', b('Save'), '.'],
          ['Have a ', code('CB_AUTH_TOKEN'), ' instead? Put it under ', b('More options'), ' and leave the password empty.'],
          ['Retina is behind Cloudflare Access. If it asks for a sign-in, a ', b('Sign in with Cloudflare'), ' button appears here: your browser opens once, and the sign-in is renewed by itself after that.'],
          ['That button needs cloudflared, installed once with ', code('winget install --id Cloudflare.cloudflared'), '. Without it, sign in to Retina in your browser and copy the ', code('CF_Authorization'), ' cookie (DevTools › Application › Cookies) into More options.'],
        ];
      },
      card:() => credCard(SERVICES[1]) },
    { id:'github', name:'GitHub Copilot', opens:'Agent Office', optional:true,
      why:'Optional: the VM Dashboard and Test Case Sync do not need it. The Agent Office\'s agents use Claude, Gemini and GPT through your Copilot licence.',
      how:() => [
        ['Easiest: click ', b('Sign in with GitHub'), '. Your browser opens GitHub, and you type the one-time code shown here.'],
        ['That needs the GitHub CLI, installed once with ', code('winget install --id GitHub.cli'), '. Reload this page afterwards.'],
        ['Or create a ', ext('https://github.com/settings/personal-access-tokens/new', 'fine-grained personal access token'), ' with ', b('Permissions › Account › Copilot Requests'), ', and paste it here. Classic ', code('ghp_'), ' tokens do not work with Copilot.'],
        ['No Copilot licence? Add an Anthropic, Google or OpenAI API key later, under Settings › AI models.'],
      ],
      card:githubCard },
  ];
  const navifyNeeded = () => !!(state.navify && state.navify.available);
  function stepDone(st) {
    if (st.id === 'navify') return !!state.navify && (!navifyNeeded() || !!(state.navify.token && state.navify.token.state === 'ok'));
    const v = state.creds && state.creds[st.id];
    if (!v) return false;
    if (st.id === 'github') return !!(v.complete && v.check && v.check.state === 'ok');
    return credWorking(SERVICES.find(s => s.id === st.id), v);
  }
  const requiredLeft = () => STEPS.filter(st => !st.optional && !stepDone(st));

  function goStep(i) {
    setup.step = Math.max(0, Math.min(STEPS.length, i)); setup.focus = true;
    renderConnections();
    $('panel-home').scrollTop = 0;
  }
  function openSetup(i) { // the guide is on Home: from Connections, go there
    setup.open = true; setup.step = i == null ? Math.max(0, STEPS.indexOf(requiredLeft()[0])) : i; setup.focus = true;
    if (route().tab !== 'home') location.hash = '#home'; else goStep(setup.step);
  }
  function closeSetup() {
    try { localStorage.setItem(SETUP_KEY, '1'); } catch {}
    setup.open = false; renderConnections();
    $('panel-home').scrollTop = 0;
  }
  $('setup-open').onclick = () => openSetup(); // at the first connection still missing (all there: the first)

  function renderSetup() {
    const i = setup.step, st = STEPS[i];
    const stepper = el('ol', { className:'stepper' },
      ...STEPS.map((s, k) => {
        const done = stepDone(s), btn = el('button', { type:'button', className:'step' + (k === i ? ' current' : '') + (done ? ' done' : ''),
          'aria-current':k === i ? 'step' : null, title:done ? 'Connected' : null },
          el('span', { className:'step-num' }, done ? '' : String(k + 1)), el('span', {}, s.name), s.optional ? el('span', { className:'step-opt' }, 'optional') : null);
        btn.onclick = () => goStep(k);
        return el('li', {}, btn);
      }),
      el('li', {}, (() => {
        const btn = el('button', { type:'button', className:'step' + (i === STEPS.length ? ' current' : ''), 'aria-current':i === STEPS.length ? 'step' : null },
          el('span', { className:'step-num' }, '★'), el('span', {}, 'Finish'));
        btn.onclick = () => goStep(STEPS.length);
        return btn;
      })()));
    const head = el('div', { className:'setup-head' },
      el('div', {}, el('h1', {}, 'Set up your connections'),
        el('p', {}, 'One at a time. Each is saved on this computer only (never sent anywhere else), so you do this once and every tool uses it from here.')),
      el('button', { className:'btn link', type:'button', onclick:closeSetup }, 'Close the guide'));

    let body, nav;
    if (!st) { // the end: what is connected, what is left, and the tools
      const left = requiredLeft();
      const rows = STEPS.map((s, k) => {
        const done = stepDone(s), notNeeded = s.id === 'navify' && state.navify && !navifyNeeded();
        const fix = done ? null : el('button', { className:'btn', type:'button', onclick:() => goStep(k) }, 'Connect');
        return el('li', {},
          el('div', {}, el('b', {}, s.name), el('span', { className:'muted' }, ' · for ' + s.opens)),
          done ? pill(notNeeded ? 'Not needed (demo data)' : 'Connected', 'ok') : pill(s.optional ? 'Skipped (optional)' : 'Not connected yet', s.optional ? '' : 'warn'),
          fix);
      });
      const tool = (tab, name) => isOpen(tab)
        ? el('a', { className:'btn', href:'#' + tab }, 'Open ' + name + ' →')
        : el('span', { className:'btn', 'aria-disabled':'true', title:'Connect ' + (access && access[tab] ? access[tab].needs.map(n => n.name).join(' and ') : 'it') + ' first' }, name + ' (locked)');
      body = el('div', { className:'setup-guide setup-end' },
        el('h2', {}, left.length ? 'Almost there' : 'You\'re all set'),
        el('p', { className:'setup-why' }, left.length
          ? 'Still to connect: ' + left.map(s => s.name).join(' and ') + '. The tools that need ' + (left.length > 1 ? 'them' : 'it') + ' stay locked until then; you can come back here any time from Home or Settings (top right).'
          : 'Everything is saved on this computer. To change something later, or when a token expires, go to Settings (top right).'),
        el('ul', { className:'setup-list' }, ...rows),
        el('div', { className:'setup-tools' }, tool('vm', 'VM Dashboard'), tool('sync', 'Test Case Sync'), el('a', { className:'btn', href:'#office' }, 'Open Agent Office →')));
      const back = el('button', { className:'btn', type:'button', onclick:() => goStep(STEPS.length - 1) }, '← Back');
      nav = el('div', { className:'setup-nav' }, back, el('span', { className:'grow' }),
        el('button', { className:'btn primary', type:'button', onclick:closeSetup }, 'Go to the Home page'));
    } else {
      const done = stepDone(st), skipped = st.id === 'navify' && state.navify && !navifyNeeded();
      const c = skipped
        ? el('article', { className:'conn compact' }, el('div', { className:'conn-head' }, el('h3', {}, 'Navify'), pill('Not needed', 'ok')),
            el('p', { className:'conn-detail' }, 'The VM Dashboard runs on demo data here, so it needs no Navify token.'))
        : st.card();
      c.dataset.conn = st.id;
      const guide = el('div', { className:'setup-guide' },
        el('p', { className:'setup-kicker' }, 'Step ' + (i + 1) + ' of ' + STEPS.length + ' · for ' + st.opens + (st.optional ? ' · optional' : '')),
        el('h2', {}, 'Connect ' + st.name),
        el('p', { className:'setup-why' }, st.why),
        el('h3', {}, 'Where to get it'),
        el('ol', { className:'setup-how' }, ...st.how().map(parts => el('li', {}, ...parts))),
        st.note ? el('p', { className:'setup-note' }, st.note) : null);
      body = el('div', { className:'setup-step' }, guide, el('div', { className:'setup-card' }, c));
      const nextName = STEPS[i + 1] ? STEPS[i + 1].name : 'Finish';
      const back = el('button', { className:'btn', type:'button', hidden:i === 0, onclick:() => goStep(i - 1) }, '← Back');
      const next = el('button', { className:'btn' + (done ? ' primary' : ''), type:'button', onclick:() => goStep(i + 1) },
        done ? 'Next: ' + nextName + ' →' : st.optional ? 'Skip: I\'ll do it later' : 'Skip for now');
      nav = el('div', { className:'setup-nav' }, back, el('span', { className:'grow' }),
        done ? null : el('span', { className:'muted setup-hint' }, st.optional ? '' : st.opens + ' stays locked until this is connected.'), next);
    }
    $('setup').replaceChildren(head, stepper, body, nav);
    if (setup.focus) { // after moving to a step: its first empty field, ready to paste into
      setup.focus = false;
      const inputs = [...$('setup').querySelectorAll('.setup-card input:not([disabled])')];
      const input = inputs.find(x => !x.value && x.offsetParent) || inputs[0]; // not a pre-filled address, nor one under More options
      if (input) input.focus({ preventScroll:true });
      else { const next = $('setup').querySelector('.setup-nav .btn.primary'); if (next) next.focus({ preventScroll:true }); }
    }
  }
  /** On the regular Home page while something the tools need is missing: back to the guide. */
  function renderBanner() {
    const box = $('setup-banner'), left = state.creds ? requiredLeft() : [];
    box.hidden = state.offline || !left.length;
    if (box.hidden) return;
    const done = STEPS.filter(s => !s.optional).length - left.length;
    box.replaceChildren(
      el('p', {}, el('b', {}, 'Finish setting up: '), done + ' of ' + (done + left.length) + ' connected. Still to connect: ' + left.map(s => s.name).join(', ') + '.'),
      el('button', { className:'btn primary', type:'button', onclick:() => openSetup() }, 'Continue setup'));
  }

  function renderConnections() {
    if (state.offline) setup.open = false; // nothing can be saved: the regular page says why
    if (wantStep && !state.offline) {
      const i = STEPS.findIndex(st => st.id === wantStep);
      if (i >= 0) { setup.open = true; setup.step = i; setup.focus = true; }
    }
    wantStep = null;
    // the guide on Home, or the cards under Connections: one card per connection on the page, so msgOf finds the one shown
    const guide = setup.open && route().tab !== 'connections';
    document.querySelectorAll('#panel-home [data-main]').forEach(x => { x.hidden = guide; });
    $('setup').hidden = !guide;
    if (guide) {
      $('connections').replaceChildren(); $('ai-connections').replaceChildren();
      renderSetup();
      return;
    }
    $('setup').replaceChildren();
    renderBanner();
    const navify = navifyCard(); navify.dataset.conn = 'navify';
    $('connections').replaceChildren(navify, ...SERVICES.map(s => { const c = credCard(s); c.dataset.conn = s.id; return c; }));
    const github = githubCard(); github.dataset.conn = 'github';
    $('ai-connections').replaceChildren(github, ...AI_SERVICES.map(s => { const c = credCard(s); c.dataset.conn = s.id; return c; }));
    const ready = id => { const v = state.creds && state.creds[id]; return v && v.ready && v.check && v.check.state === 'ok'; };
    $('ai-summary').textContent = state.offline ? '' : ready('github') ? 'Copilot connected' : ['anthropic', 'gemini', 'openai'].some(ready) ? 'API keys only' : 'Nothing connected';
    $('offline').hidden = !state.offline;
    const c = state.creds || {};
    const done = [state.navify && state.navify.token && state.navify.token.state === 'ok',
      ...['azure_devops', 'retina'].map(id => c[id] && c[id].complete && c[id].check && c[id].check.state === 'ok')].filter(Boolean).length;
    $('conn-summary').textContent = state.offline ? '' : done + ' of 3 connected';
  }
  async function refreshConnections() {
    const [navify, creds, cf, gh] = await Promise.allSettled([call('GET', '/api/navify/status'), call('GET', '/api/credentials'),
      call('GET', '/api/cloudflare/status'), call('GET', '/api/github/status')]);
    state = { navify:navify.value || null, creds:creds.value || null, cf:cf.value || null, gh:gh.value || null, offline:creds.status === 'rejected' };
    if (!setup.decided && !state.offline) { // the first time: the guide opens by itself until it is closed once
      setup.decided = true;
      const todo = STEPS.findIndex(st => !st.optional && !stepDone(st));
      if (todo >= 0 && !setupClosed()) { setup.open = true; setup.step = todo; setup.focus = true; }
    }
    renderConnections();
  }

  let lastHome = 0;
  function refreshHome() {
    if (Date.now() - lastHome < 2000) { renderConnections(); return; } // Home <-> Connections: the cards move with you
    lastHome = Date.now();
    loadVmSummary(); loadOfficeSummary();
    refreshConnections().then(refreshAccess);
  }
  setInterval(() => { if (!$('panel-home').hidden || !$('panel-connections').hidden) { lastHome = 0; loadVmSummary(); refreshAccess(); } }, 60000);
  // which tabs are open is known before the first one is shown (a link straight to #sync must not flash the tool)
  refreshAccess().finally(showTab);
})();
