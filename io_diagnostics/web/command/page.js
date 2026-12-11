// The Command Panel page (web/command/index.html?path=<entity>): the part's command surface on its own page, outside the entity page.
// It draws, from GET /api/v1/node, the Command console when the part's plugin declares one (IOCommandTab, detail/command.js: the same
// mount the entity page's Command tab used) and the contract page's command-form Sections (IOContractPage, read-only, as before).
// Closing this page ends the console session: command.js closes it on pagehide, and the host stops the board when the poll stops.
'use strict';
(function () {
  const params = new URLSearchParams(location.search);
  const path = params.get('path') || '';
  const main = document.querySelector('[data-cmdp]');
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  document.querySelector('[data-cmdp-back]').href = `../?sel=${encodeURIComponent(path)}&page=utilities`;

  async function start() {
    if (!path) { main.innerHTML = '<div class="muted">No part named: open this page from a part\'s Utilities ("Open Command Panel").</div>'; return; }
    let node;
    try {
      const response = await fetch(`../api/v1/node?path=${encodeURIComponent(path)}`, { cache: 'no-store' });
      node = await response.json();
      if (!response.ok || node.error) throw new Error(node.error || `HTTP ${response.status}`);
    } catch (error) { main.innerHTML = `<div class="muted">The host did not answer for ${esc(path)}: ${esc(error.message || error)}</div>`; return; }
    const entity = node.node || {};
    const name = entity.name || path;
    document.title = `Command · ${name}`;
    document.querySelector('[data-cmdp-title]').textContent = `Command · ${name}`;
    document.querySelector('[data-cmdp-sub]').textContent = path;
    const command = node.command || {};
    const cp = node.contract_page;
    const CP = window.IOContractPage;
    // WHY the page's own "Command" section goes when the console is there: it is a read-only form of what the console sends
    const forms = cp && CP ? CP.sectionsIn(cp, 'command').filter((s) => !(command.supported && /^command$/i.test(s.title))) : [];
    if (!command.supported && !forms.length) { main.innerHTML = `<div class="muted">${esc(name)} has no command surface: its plugin declares no console and its contract page no command form.</div>`; return; }
    if (CP) CP.injectCss();
    main.innerHTML = (command.supported ? '<section class="cmdp-sec" data-cmdp-console><h2>Console</h2><div class="d6-cmd" data-d6-cmd></div></section>' : '')
      + forms.map((s) => `<section class="cmdp-sec" data-cmdp-section="${s.index}"><h2>${esc(s.title)}</h2>${CP.render(cp, s.index, null, { path, note: false })}</section>`).join('');
    if (command.supported && window.IOCommandTab) {
      window.IOCommandTab.mount(main.querySelector('[data-d6-cmd]'), { path, name, backend: command.backend, panel: command.panel, verbs: command.verbs });
    }
  }
  start();
})();
