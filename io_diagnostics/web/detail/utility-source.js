// What a utility row says about where it comes from (PEP 0018), shared by the Utilities tab (detail/d6.js) and the header's Utilities ▾
// menu (app.js, over any utilities/*.js menu): its source chip, whether it is greyed because its owner is down, and the one
// "Start owner" line. WHY one helper (PEP 0018 fix lane, 2026-12-11): the menu and the tab are "basically the same buttons" (Zach,
// 2026-10-29), and the menu had lost the chip and the grey the tab drew.
'use strict';
(function (root) {
  const CHIP = { live: 'live', cached: 'last seen', standard: 'standard', ownerless: 'owner-free', plugin: 'plugin', host: 'host' };
  const OWNER_SOURCES = new Set(['live', 'cached', 'standard']);
  const esc = (value) => String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // an owner utility whose owner is down: greyed, still runnable (the host starts the owner first)
  function ownerDown(action) {
    return Boolean(action) && action.owner_state === 'down' && OWNER_SOURCES.has(action.source);
  }
  // WHY "last seen on <name>" (PEP 0018 fix lane): the last-seen cache is per driver + version, so a device that never had an owner
  // shows a list another device's owner reported; the chip says which one
  function chipText(action) {
    const text = action && CHIP[action.source];
    if (!text) return '';
    const seen = action.source === 'cached' && action.seen_on;
    return seen && seen.here === false && seen.name ? `${text} on ${seen.name}` : text;
  }
  function chipHtml(action, cls = 'd6-src-chip') {
    const text = chipText(action);
    if (!text) return '';
    const seen = action.source === 'cached' && action.seen_on;
    const title = seen && seen.time ? ` title="${esc(`seen on ${seen.device || seen.name || 'a device'} at ${seen.time}`)}"` : '';
    return ` <span class="${esc(cls)}" data-src="${esc(action.source)}"${title}>${esc(text)}</span>`;
  }
  // the one "Start owner" line over greyed rows: '' when nothing is greyed or the host offers no start_owner
  function startOwnerHtml(actions, { runnable, reason, cls = 'd6-owner-down' }) {
    const start = (actions || []).find((action) => action.name === 'start_owner');
    if (!start || !(actions || []).some(ownerDown)) return '';
    const ok = runnable(start);
    // WHY no "owner" in the words (PEP 0019 amendment, 2026-12-11): a person reads it as the device's like_keras deployment
    return `<div class="${esc(cls)}" data-start-owner-hint>Nothing runs this device yet: its utilities are greyed and start its deployment when run. `
      + `<button class="btn" data-util="start_owner" data-d6-start-owner${ok ? '' : ` disabled title="${esc(reason(start))}"`}>${esc(start.title || 'Start deployment')}</button></div>`;
  }
  // a utility menu's html (utilities/*.js draw rows by [data-util-row]): each row gains its chip (beside its title) and the owner-down
  // grey, and the menu gains the Start owner line on top. WHY over the drawn html, not in each menu: every menu variant gets it.
  function decorateMenu(html, actions, { runnable, reason }) {
    if (typeof document === 'undefined' || !html) return html;
    const by = new Map((actions || []).map((action) => [action.name, action]));
    const box = document.createElement('div');
    box.innerHTML = html;
    for (const row of box.querySelectorAll('[data-util-row]')) {
      const action = by.get(row.dataset.utilRow);
      if (!action) continue;
      if (ownerDown(action)) row.classList.add('is-owner-down');
      const chip = chipHtml(action, 'u-src-chip');
      const title = row.querySelector('.u-title');
      if (!chip || row.querySelector('[data-src]')) continue;
      if (!title) { row.insertAdjacentHTML('beforeend', chip); continue; }
      // WHY beside the title, not inside it: the title's own text stays the utility's name (the menus' tests read it)
      const line = document.createElement('span');
      line.className = 'u-titleline';
      title.replaceWith(line);
      line.appendChild(title);
      line.insertAdjacentHTML('beforeend', chip);
    }
    return startOwnerHtml(actions, { runnable, reason, cls: 'u-owner-down' }) + box.innerHTML;
  }

  root.IOUtilitySource = { CHIP, OWNER_SOURCES, ownerDown, chipText, chipHtml, startOwnerHtml, decorateMenu };
})(typeof window !== 'undefined' ? window : globalThis);
