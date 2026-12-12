// "Open in ▾": ONE split button per entity, on the dx page's top bar (every tab) and the classic header. The main button runs the
// remembered pick, else the first target that can work of Foxglove (local) → Foxglove (web) → Rerun (local) → Rerun (web); the caret
// opens the four, each enabled only when it can work, disabled with its reason in words otherwise (never hidden).
// WHY: Zach, 2026-12-12, "a open in rerun button easily avaliable on each page ... default can be like foxglove local if its support"
// — docs/peps/0026-one-open-in-menu-per-entity-foxglove-local.md.
//
// Inputs: a node's `rerun` / `foxglove` fields (docs/api-v1.md; a component row's from component_viewers.py) and the host's installed
// apps (GET /api/v1/viewers). Web targets are links the person's click opens; local ones are POST /api/v1/viewers/open {path, target}:
// the host opens the app on the address it reads itself. Read-only: nothing here starts or stops a deployment.
// A plain script (window.IOOpenIn), so the classic page's scripts and the dx module share it, and node can require() it for its tests.
'use strict';
(function (root) {
  const TARGETS = [
    { id: 'foxglove_local', field: 'foxglove', where: 'local', name: 'Foxglove (local)' },
    { id: 'foxglove_web', field: 'foxglove', where: 'web', name: 'Foxglove (web)' },
    { id: 'rerun_local', field: 'rerun', where: 'local', name: 'Rerun (local)' },
    { id: 'rerun_web', field: 'rerun', where: 'web', name: 'Rerun (web)' },
  ];
  const PICK_KEY = 'robotdx.open-in.pick';
  const API = '/api/v1/viewers';
  const REASONS = {
    'Recorder not running': "No recorder is streaming this device — start its deployment's data recorder",
    "Not in the recorder's device list": "No recorder is streaming this device — add it to its deployment's data recorder",
  };
  const NOT_ELIGIBLE = 'The data recorder keeps no stream for this kind of part';
  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const isWeb = (u) => /^https?:\/\//i.test(String(u || '').trim());
  const query = (url, name) => { try { return new URL(String(url)).searchParams.get(name); } catch (_) { return null; } };

  // ---- the pure model ---------------------------------------------------------------------------------------------------------
  /** A stream field -> {ok, href, live, label, hint, reason, cmd}. */
  function stream(node, field) {
    const r = node && node[field];
    if (!r) return { ok: false, reason: NOT_ELIGIBLE, cmd: '' };
    if (r.url && isWeb(r.url)) {
      let hint = '';
      if (field === 'rerun') hint = r.note || (r.tab ? `its tab: ${r.tab}` : '');
      else if (r.layout_id) hint = `opens on its saved layout${r.layout ? ` (${String(r.layout).split('/').pop()})` : ''}`;
      else if (r.layout) hint = `import layout ${r.layout}`;
      else hint = r.note || '';
      return { ok: true, href: String(r.url).trim(), live: Boolean(r.live), label: r.label || '', assumed: Boolean(r.assumed), hint, r };
    }
    if (r.url) return { ok: false, reason: `Not a web address: ${r.url}`, cmd: '' };
    return { ok: false, reason: REASONS[r.absent] || r.absent || NOT_ELIGIBLE, cmd: r.start_cmd || '' };
  }
  const grpcOf = (r) => {
    const g = (r && r.grpc) || query(r && r.url, 'url');
    return g && /^rerun\+https?:\/\//.test(g) ? g : null;
  };
  const wsOf = (r) => {
    const w = (r && r.ws) || query(r && r.url, 'ds.url');
    return w && /^wss?:\/\//.test(w) ? w : null;
  };

  /** The four targets for a node, given the host's installed apps (null while unknown). */
  function targets(node, apps) {
    return TARGETS.map((t) => {
      const s = stream(node, t.field);
      const base = { id: t.id, name: t.name, field: t.field, where: t.where, live: Boolean(s.live), label: s.label || '', hint: s.hint || '', cmd: s.cmd || '',
        tab: (s.r && s.r.tab) || '', layout: (s.r && s.r.layout) || '' };
      if (!s.ok) return { ...base, enabled: false, reason: s.reason };
      if (t.where === 'web') return { ...base, enabled: true, reason: '', href: s.href };
      const app = apps ? apps[t.id] : null;
      if (t.id === 'rerun_local') {
        const grpc = grpcOf(s.r);
        if (!grpc) return { ...base, enabled: false, reason: 'The recorder names no gRPC address for the native Rerun viewer' };
        if (!apps) return { ...base, enabled: false, reason: 'Checking whether the Rerun viewer is installed here…' };
        if (!app || !app.available) return { ...base, enabled: false, reason: (app && app.why) || 'No native Rerun viewer on this computer' };
        return { ...base, enabled: true, reason: '', grpc };
      }
      if (!wsOf(s.r)) return { ...base, enabled: false, reason: 'The recorder names no Foxglove WebSocket address' };
      if (!apps) return { ...base, enabled: false, reason: 'Checking whether Foxglove is installed here…' };
      if (!app || !app.available) {
        // WHY a fallback, not off: the browser may run on a computer that has the app; Foxglove's own link asks it to open there
        const why = (app && app.why) || 'Foxglove is not installed on this computer';
        return { ...base, enabled: true, fallback: true, reason: '', href: `${s.href}&openIn=desktop`,
          hint: `${why}: opens the desktop app through the browser${base.hint ? ` · ${base.hint}` : ''}` };
      }
      return { ...base, enabled: true, reason: '', ws: wsOf(s.r) };
    });
  }

  /** The main button's target: the remembered one while it can work, else the first real (non-fallback) one that can; null if none. */
  function pick(list, remembered) {
    const mine = list.find((t) => t.id === remembered && t.enabled);
    if (mine) return mine.id;
    const first = list.find((t) => t.enabled && !t.fallback);
    return first ? first.id : null;
  }

  /** The split button, its menu and the reasons line, as HTML. ``opts``: {remembered, menuOpen, status: {text, bad}}. */
  function html(node, apps, opts = {}) {
    const list = targets(node, apps);
    const chosen = pick(list, opts.remembered === undefined ? remembered() : opts.remembered);
    const main = list.find((t) => t.id === chosen) || list.find((t) => t.id === opts.remembered) || list[0];
    const p = esc((node && node.path) || '');
    const dot = (t) => `<span class="io-open-dot${t.live && t.enabled ? ' on' : ''}" aria-hidden="true"></span>`;
    const tip = (t) => (t.enabled ? [t.label, t.hint, t.live ? 'streaming now' : 'listed by the recorder, not streaming now'] : [t.reason]).filter(Boolean).join(' · ');
    const label = `Open in ${esc(main.name)}`;
    const mainHtml = chosen && main.href
      ? `<a class="dx-btn io-open-main" data-open-in-run="${main.id}" data-path="${p}" href="${esc(main.href)}" target="_blank" rel="noopener" title="${esc(tip(main))}">${dot(main)}${label}</a>`
      : `<button type="button" class="dx-btn io-open-main" data-open-in-run="${chosen ? main.id : ''}" data-path="${p}"${chosen ? '' : ' disabled'} title="${esc(tip(main))}">${dot(main)}${label}</button>`;
    const caret = `<button type="button" class="dx-btn io-open-caret" data-open-in-caret data-path="${p}" aria-haspopup="menu" aria-expanded="${opts.menuOpen ? 'true' : 'false'}" title="Open in another viewer">▾</button>`;
    const rows = list.map((t) => {
      const data = `${t.tab ? ` data-tab="${esc(t.tab)}"` : ''}${t.layout ? ` data-layout="${esc(t.layout)}"` : ''}`;
      const words = `<span class="io-open-row-name">${dot(t)}${esc(t.name)}${t.id === chosen ? ' <span class="io-open-default">default</span>' : ''}</span>`
        + `<span class="io-open-row-hint">${esc(t.enabled ? (t.hint || t.label || (t.where === 'local' ? 'opens the app on this computer' : 'opens in a new tab')) : t.reason)}</span>`;
      if (!t.enabled) return `<button type="button" role="menuitem" class="io-open-row" data-open-in-item="${t.id}" data-path="${p}" aria-disabled="true" disabled title="${esc(t.reason)}">${words}</button>`;
      if (t.href) return `<a role="menuitem" class="io-open-row" data-open-in-item="${t.id}" data-path="${p}"${data} href="${esc(t.href)}" target="_blank" rel="noopener" title="${esc(tip(t))}">${words}</a>`;
      return `<button type="button" role="menuitem" class="io-open-row" data-open-in-item="${t.id}" data-path="${p}"${data} title="${esc(tip(t))}">${words}</button>`;
    }).join('');
    const menu = `<div class="io-open-menu" role="menu" aria-label="Open this entity in a viewer"${opts.menuOpen ? '' : ' hidden'}>${rows}</div>`;
    // nothing can open: the stream's reason (and its fix) in words on the bar, as before the menu
    const why = [];
    if (!chosen) {
      for (const t of list.filter((x) => x.where === 'web')) {
        const said = why.find((w) => w.reason === t.reason && w.cmd === t.cmd);
        if (said) said.names.push(t.field === 'rerun' ? 'Rerun' : 'Foxglove'); else why.push({ reason: t.reason, cmd: t.cmd, names: [t.field === 'rerun' ? 'Rerun' : 'Foxglove'] });
      }
    }
    const words = why.map((w) => `${why.length > 1 ? `${w.names.join(', ')}: ` : ''}${esc(w.reason)}${w.cmd ? ` <code>${esc(w.cmd)}</code>` : ''}`).join(' · ');
    const status = opts.status && opts.status.text ? `<span class="io-open-status${opts.status.bad ? ' bad' : ''}" role="status">${esc(opts.status.text)}</span>` : '';
    return `<span class="io-open-split">${mainHtml}${caret}${menu}</span>${status}${words ? `<span class="dx-open-why io-open-why">${words}</span>` : ''}`;
  }

  // ---- the page side: state, drawing, clicks ----------------------------------------------------------------------------------------
  const store = {
    get() { try { return root.localStorage ? root.localStorage.getItem(PICK_KEY) : null; } catch (_) { return null; } },
    set(v) { try { if (root.localStorage) root.localStorage.setItem(PICK_KEY, v); } catch (_) { /* private window: this visit only */ } },
  };
  function remembered() { return store.get(); }
  const nodes = new Map();       // path -> the node last drawn for it (a click reads its targets)
  const statuses = new Map();    // path -> {text, bad} after a local open
  let menuFor = null;            // the path whose menu is open
  let apps = null;               // GET /api/v1/viewers, once
  let asked = false;

  function loadApps() {
    if (asked || typeof root.fetch !== 'function' || typeof document === 'undefined') return;
    asked = true;
    root.fetch(API, { cache: 'no-store' }).then((r) => r.json()).then((found) => { apps = found; patch(); })
      .catch(() => { apps = { foxglove_local: { available: false, why: 'The host did not say which apps it has' }, rerun_local: { available: false, why: 'The host did not say which apps it has' } }; patch(); });
  }
  /** The control for one node, kept in a [data-open-in] slot so a click or an answer can redraw it in place. */
  function slot(node) {
    loadApps();
    const path = (node && node.path) || '';
    if (path) nodes.set(path, node);
    return `<span class="io-open" data-open-in data-path="${esc(path)}" role="group" aria-label="Open this entity in a viewer">${inner(path)}</span>`;
  }
  function inner(path) {
    return html(nodes.get(path) || { path }, apps, { remembered: remembered(), menuOpen: menuFor === path, status: statuses.get(path) });
  }
  function patch() {
    if (typeof document === 'undefined') return;
    for (const el of document.querySelectorAll('[data-open-in]')) {
      const next = inner(el.dataset.path || '');
      if (el.__openInHtml !== next) { el.innerHTML = next; el.__openInHtml = next; }
    }
  }
  function setMenu(path) { menuFor = path; patch(); }

  async function run(path, id) {
    const t = targets(nodes.get(path) || { path }, apps).find((x) => x.id === id);
    if (!t || !t.enabled) return null;
    store.set(id);
    menuFor = null;
    if (t.href) { statuses.delete(path); patch(); return { opened: id, href: t.href }; } // the link's own click opens it
    statuses.set(path, { text: `Opening ${t.name}…` });
    patch();
    let answer = null;
    try {
      const response = await root.fetch(`${API}/open`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-IO-Diagnostics': 'ui' }, body: JSON.stringify({ path, target: id }) });
      answer = await response.json();
      statuses.set(path, answer.opened ? { text: `Opened in ${t.name}` } : { text: `${t.name}: ${answer.why || answer.error || answer.refused}`, bad: true });
    } catch (error) {
      statuses.set(path, { text: `${t.name} failed: ${error && error.message ? error.message : error}`, bad: true });
    }
    patch();
    return answer;
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('click', (event) => {
      const el = event.target && event.target.closest ? event.target.closest('[data-open-in-run],[data-open-in-caret],[data-open-in-item]') : null;
      if (!el) { if (menuFor !== null && !(event.target.closest && event.target.closest('.io-open-menu'))) setMenu(null); return; }
      const path = el.dataset.path || '';
      if (el.hasAttribute('data-open-in-caret')) { event.preventDefault(); setMenu(menuFor === path ? null : path); return; }
      if (el.disabled || el.getAttribute('aria-disabled') === 'true') { event.preventDefault(); return; }
      const id = el.dataset.openInRun || el.dataset.openInItem;
      if (!el.getAttribute('href')) event.preventDefault();   // a link opens its own tab; a button asks the host
      run(path, id);
    });
    document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && menuFor !== null) setMenu(null); });
    if (!document.getElementById('io-open-css')) {
      const style = document.createElement('style');
      style.id = 'io-open-css';
      // WHY fallbacks to both token sets: the dx page has data-ui's --dv-*, the classic page its own --line / --panel
      style.textContent = '.io-open{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0;margin-left:6px}'
        + '.io-open-split{position:relative;display:inline-flex;align-items:stretch}'
        + '.io-open .dx-btn{font:inherit;font-size:13px;padding:4px 10px;border:1px solid var(--dv-border,var(--line,#8886));border-radius:var(--dv-radius,6px);background:var(--dv-bg,var(--panel,Canvas));color:var(--dv-fg,inherit);cursor:pointer;white-space:nowrap;text-decoration:none;display:inline-flex;align-items:center;gap:6px}'
        + '.io-open .dx-btn:hover{background:var(--dv-hover,var(--hover,#8882))}'
        + '.io-open .io-open-main{border-top-right-radius:0;border-bottom-right-radius:0}'
        + '.io-open .io-open-caret{border-left:none;border-top-left-radius:0;border-bottom-left-radius:0;padding:4px 7px}'
        + '.io-open .io-open-main[disabled]{cursor:not-allowed;color:var(--dv-muted,#888);border-style:dashed}'
        + '.io-open-dot{width:7px;height:7px;border-radius:50%;border:1px solid var(--dv-muted,#888);box-sizing:border-box;flex:none}'
        + '.io-open-dot.on{background:var(--io-ok,#2e9d5b);border-color:transparent}'
        + '.io-open-menu{position:absolute;top:calc(100% + 4px);right:0;z-index:1000;min-width:300px;max-width:min(460px,calc(100vw - 24px));display:flex;flex-direction:column;padding:4px;'
        + 'background:var(--dv-bg,var(--panel,Canvas));color:var(--dv-fg,CanvasText);border:1px solid var(--dv-border,var(--line,#8886));border-radius:var(--dv-radius,6px);box-shadow:0 6px 24px #0003}'
        + '.io-open-menu[hidden]{display:none}'
        + '.io-open-row{font:inherit;font-size:13px;text-align:left;display:flex;flex-direction:column;gap:2px;padding:6px 8px;border:0;border-radius:4px;background:transparent;color:inherit;cursor:pointer;text-decoration:none}'
        + '.io-open-row:hover:not([disabled]){background:var(--dv-hover,#8882)}'
        + '.io-open-row[disabled]{cursor:not-allowed;opacity:.6}'
        + '.io-open-row-name{display:inline-flex;align-items:center;gap:6px;font-weight:500}'
        + '.io-open-row-hint{font-size:12px;color:var(--dv-muted,#888);overflow-wrap:anywhere;padding-left:13px}'
        + '.io-open-default{font-size:11px;font-weight:400;color:var(--dv-muted,#888);border:1px solid currentColor;border-radius:3px;padding:0 4px}'
        + '.io-open-status{font-size:12px;color:var(--dv-muted,#888)}.io-open-status.bad{color:var(--warn,#b26b00)}'
        + '.io-open-why{color:var(--dv-muted,#888);font-size:12px;max-width:70ch}'
        + '.io-open-why code{font-size:11px;padding:0 3px;border-radius:3px;background:var(--dv-subtle,transparent);user-select:all}';
      document.head.appendChild(style);
    }
  }
  root.IOOpenIn = { TARGETS, targets, pick, html, slot, patch, run, internals: { nodes, statuses, get apps() { return apps; }, set apps(v) { apps = v; } } };
})(typeof window !== 'undefined' ? window : globalThis);
