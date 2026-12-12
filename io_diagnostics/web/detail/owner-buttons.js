// The per-device deployment buttons in the entity header: Start / Stop when no like_keras deployment runs for the device, Attach /
// Detach when one does (io_diagnostics/owner_control.py over the lk CLI, GET|POST /api/v1/deployments). Zach, 2026-12-11: "if its not running then you get start/stop if it is
// running you get attach/detach ... robot dx is a debugging thing it shouldn't take precedence really".
//   - not running            -> [Start]; Stop appears only after THIS page pressed Start and the deployment is up (RobotDx never
//                               stops a deployment something else started)
//   - running                -> [Detach] while RobotDx reads it, [Attach] once detached. Detach drops RobotDx's own reads only; the
//                               deployment keeps running
//   - held by another process -> [Start] disabled, the why in its tooltip
//   - a refused start / stop -> its why, inline beside the buttons
// The header redraws often, so html() draws from a cache and the answers patch [data-owner-buttons] in place.
'use strict';
(function (root) {
  const POLL_MS = 3000;
  const UI = { 'Content-Type': 'application/json', 'X-IO-Diagnostics': 'ui' };
  const UP = new Set(['running', 'started', 'already-running']);
  const DOWN = new Set(['not-running', 'stopped']);
  const cache = new Map(); // row path -> {info, at, inflight, busy, why}
  const startedHere = new Set(); // device keys this page started (WHY: Stop only for those, see above)
  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

  // The pure part: what to show for one device. ``info``: GET /api/v1/deployments?path= (null while unknown); ``local``: {startedHere, busy, why}.
  // Returns null (draw nothing: not a USB device, or the launcher does not know it) or {buttons: [{verb, label, disabled, title}], why}.
  function decide(info, local) {
    if (!info || !info.device || info.exit === 2) return null;
    const state = info.state;
    const busy = Boolean(local && local.busy);
    const buttons = [];
    if (state === 'held-by-other') {
      buttons.push({ verb: 'start', label: 'Start', disabled: true, title: info.why || 'another process (not a like_keras deployment) holds this device' });
    } else if (UP.has(state)) {
      buttons.push(info.attached === false
        ? { verb: 'attach', label: 'Attach', disabled: busy, title: `RobotDx reads this device's deployment again${info.address ? ` at ${info.address}` : ''}` }
        : { verb: 'detach', label: 'Detach', disabled: busy, title: 'RobotDx stops reading this device\'s deployment; it keeps running' });
      if (local && local.startedHere) buttons.push({ verb: 'stop', label: 'Stop', disabled: busy, title: 'stop the deployment this page started (lk stop)' });
    } else if (DOWN.has(state)) {
      buttons.push({ verb: 'start', label: 'Start', disabled: busy, title: 'start this device\'s like_keras deployment (lk start)' });
    } else {
      buttons.push({ verb: 'start', label: 'Start', disabled: true, title: info.why || `deployment state: ${state || 'unknown'}` });
    }
    return { buttons, why: (local && local.why) || '' };
  }

  function entry(path) {
    if (!cache.has(path)) cache.set(path, { info: null, at: 0, inflight: false, busy: false, why: '' });
    return cache.get(path);
  }
  function localOf(item) {
    return { startedHere: Boolean(item.info && startedHere.has(item.info.device)), busy: item.busy, why: item.why };
  }
  function inner(path) {
    const item = entry(path);
    const shown = decide(item.info, localOf(item));
    if (!shown) return '';
    return shown.buttons.map((b) => `<button class="d6-owner-btn" data-owner-verb="${esc(b.verb)}" data-owner-path="${esc(path)}"`
      + `${b.disabled ? ' disabled' : ''} title="${esc(b.title)}">${esc(b.label)}</button>`).join('')
      + (shown.why ? `<span class="d6-owner-why" data-owner-why title="${esc(shown.why)}">${esc(shown.why)}</span>` : '');
  }
  function patch(path) {
    if (typeof document === 'undefined') return;
    for (const el of document.querySelectorAll('[data-owner-buttons]')) if (el.dataset.path === path) el.innerHTML = inner(path);
  }
  async function refresh(path) {
    const item = entry(path);
    if (item.inflight) return;
    item.inflight = true;
    try {
      const response = await root.fetch(`/api/v1/deployments?path=${encodeURIComponent(path)}`, { cache: 'no-store' });
      item.info = await response.json();
      if (item.info && !UP.has(item.info.state)) startedHere.delete(item.info.device);
    } catch (_) { /* the next poll asks again */ }
    item.at = Date.now();
    item.inflight = false;
    patch(path);
  }
  // the header's slot; asks the host again when the answer is older than POLL_MS
  function html(path) {
    const item = entry(path);
    if (Date.now() - item.at > POLL_MS && !item.inflight && !(typeof document !== 'undefined' && document.hidden)) refresh(path);
    return `<span class="d6-owner" data-owner-buttons data-path="${esc(path)}">${inner(path)}</span>`;
  }
  async function press(path, verb) {
    const item = entry(path);
    if (item.busy || !item.info) return;
    item.busy = true; item.why = '';
    patch(path);
    const body = verb === 'attach' || verb === 'detach' ? { path } : { device: item.info.device };
    try {
      const response = await root.fetch(`/api/v1/deployments/${verb}`, { method: 'POST', headers: UI, body: JSON.stringify(body) });
      const answer = await response.json();
      if (verb === 'start' && answer.state === 'started') startedHere.add(item.info.device);
      if (verb === 'stop' && (answer.state === 'stopped' || answer.state === 'not-running')) startedHere.delete(item.info.device);
      if (answer.state === 'refused' || answer.state === 'held-by-other' || answer.refused || answer.error) {
        item.why = `${verb} refused: ${answer.why || answer.error || answer.refused}`;
      }
    } catch (error) {
      item.why = `${verb} failed: ${error && error.message ? error.message : error}`;
    }
    item.busy = false;
    item.at = 0;
    await refresh(path);
  }
  if (typeof document !== 'undefined') {
    document.addEventListener('click', (event) => {
      const button = event.target && event.target.closest ? event.target.closest('[data-owner-verb]') : null;
      if (!button || button.disabled) return;
      event.preventDefault();
      press(button.dataset.ownerPath, button.dataset.ownerVerb);
    });
    if (!document.getElementById('d6-owner-css')) {
      const style = document.createElement('style');
      style.id = 'd6-owner-css';
      style.textContent = '.d6-owner{display:inline-flex;gap:6px;align-items:center;margin-left:10px}'
        + '.d6-owner-btn{font:inherit;font-size:12px;padding:1px 10px;border-radius:4px;border:1px solid var(--line,#8884);background:var(--panel,transparent);color:inherit;cursor:pointer}'
        + '.d6-owner-btn:disabled{opacity:.5;cursor:default}'
        + '.d6-owner-why{font-size:12px;color:var(--warn,#b26b00);max-width:40ch;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}';
      document.head.appendChild(style);
    }
  }
  root.IOOwnerButtons = { decide, html, press, refresh, internals: { cache, startedHere } };
})(typeof window !== 'undefined' ? window : globalThis);
