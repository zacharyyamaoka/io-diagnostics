// IOConsole: the Command tab's typed console, one small piece every device's Command panel reuses (docs/command-v1.md).
// WHY its own file (Zach, 2026-12-10: "build the console as its own small reusable piece ... RealSense, OBSBOT and the arm reuse it
// next"): the console knows nothing about a device. A device brings a VERB TABLE (web/detail/verbs/<device>.js, window.IOConsoleVerbs)
// that says what can be typed (completion tree, live hint, help lines); the console owns the input, the history, Tab completion, the
// output (typed lines, replies, and the GUI's echoes tagged GUI) and the POST of a typed line to /api/v1/command.
//
//   const con = IOConsole.create({ verbs: IOConsoleVerbs.moteus, prompt: 'CAN 11', historyKey: '...',
//     session: () => ({ path, token }), onTyped: (line) => {...}, onLost: (message) => {...}, context: () => ({...}) });
//   host.appendChild(con.el); con.print('text', 'info'); con.echo('d pos 0 0 1', 'dial', streamKey); await con.send('d stop', { source: 'gui' });
'use strict';
(function (root) {
  const read = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch (_) { return fallback; } };
  const write = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* this page only */ } };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const MAX_LINES = 600;
  // the line classes are c-in / c-ok / c-err / c-info / c-ev / c-echo. WHY the prefix: app.css styles a bare .ev as an Activity row grid
  const LOCAL = new Set(['help', 'clear']);

  async function post(endpoint, op, body, keepalive = false) {
    const response = await fetch(endpoint, { method: 'POST', keepalive, headers: { 'Content-Type': 'application/json', 'X-IO-Diagnostics': 'ui' }, body: JSON.stringify({ op, ...body }) });
    let data = {};
    try { data = await response.json(); } catch (_) { data = { ok: false, message: `HTTP ${response.status}` }; }
    return { status: response.status, ...data };
  }

  function create(options) {
    const verbs = options.verbs || {};
    const endpoint = options.endpoint || '/api/v1/command';
    const ctx = () => (options.context ? options.context() : {});
    const lines = options.lines || []; // kept by the caller across mounts: the console's history of output
    let history = read(options.historyKey, []);
    let hIdx = history.length;
    let lastEcho = null;

    const el = document.createElement('div');
    el.className = 'iocon';
    el.innerHTML = `<div class="iocon-head"><b>Console</b><span>${esc(verbs.subtitle || '')}</span></div>`
      + '<div class="iocon-out" aria-live="polite"></div>'
      + `<div class="iocon-in-row"><span class="iocon-prompt"></span><input autocomplete="off" spellcheck="false" aria-label="Console line" placeholder="${esc(verbs.placeholder || 'type a command (Tab completes, ↑↓ history, help)')}"></div>`
      + '<div class="iocon-hint"></div>';
    const out = el.querySelector('.iocon-out'), input = el.querySelector('input'), hint = el.querySelector('.iocon-hint'), promptEl = el.querySelector('.iocon-prompt');
    const setPrompt = (text) => { promptEl.textContent = `${text} ›`; };
    setPrompt(options.prompt || '');

    function lineEl(entry) {
      const d = document.createElement('div');
      if (entry.echo) {
        d.className = 'c-echo';
        const tag = document.createElement('span'); tag.className = 'tag'; tag.textContent = 'GUI';
        const code = document.createElement('span'); code.className = 'code'; code.textContent = entry.text;
        const cnt = document.createElement('span'); cnt.className = 'cnt'; cnt.textContent = entry.cnt || '';
        d.append(tag, code, cnt);
        if (entry.why) { const w = document.createElement('span'); w.className = 'why'; w.textContent = entry.why; d.append(w); }
      } else { d.className = entry.cls ? `c-${entry.cls}` : ''; d.textContent = entry.text; }
      return d;
    }
    function append(entry) {
      lines.push(entry);
      if (lines.length > MAX_LINES) lines.splice(0, lines.length - MAX_LINES);
      const d = lineEl(entry);
      out.appendChild(d);
      while (out.childElementCount > MAX_LINES) out.firstChild.remove();
      out.scrollTop = out.scrollHeight;
      return d;
    }
    for (const entry of lines) out.appendChild(lineEl(entry));

    const print = (text, cls = '') => { lastEcho = null; return append({ text, cls }); };
    const printReplies = (reply) => { for (const r of reply || []) print(r, r.startsWith('ERR') ? 'err' : r.startsWith('#') ? 'info' : 'ok'); };
    // the GUI's echo: the exact line it sent, tagged GUI. Echoes with the same streamKey collapse into one row (its text follows the
    // latest line; count() sets "×N sent" from the console process's own resend count)
    function echo(line, why = '', streamKey = null) {
      if (streamKey && lastEcho && lastEcho.key === streamKey) { lastEcho.entry.text = line; lastEcho.code.textContent = line; return; }
      const entry = { echo: true, text: line, why, cnt: '' };
      const d = append(entry);
      lastEcho = streamKey ? { key: streamKey, entry, code: d.querySelector('.code'), cnt: d.querySelector('.cnt') } : null;
    }
    function count(line, sent) {
      if (lastEcho && lastEcho.entry.text === line) { lastEcho.entry.cnt = `×${sent} sent`; lastEcho.cnt.textContent = lastEcho.entry.cnt; }
    }

    async function send(line, { source = 'term', why = '' } = {}) {
      const session = options.session ? options.session() : null;
      if (!session || !session.token) { print('not connected: the console is opening', 'err'); return null; }
      if (source === 'term') print(line, 'in'); else echo(line, why);
      let answer;
      try { answer = await post(endpoint, 'line', { path: session.path, token: session.token, line }); } catch (error) { print(`ERR ${error.message}`, 'err'); return null; }
      if (answer.refused === 'NoCommandSession' || answer.refused === 'ConsoleExited') { if (options.onLost) options.onLost(answer.message); return answer; }
      // WHY a hook: a panel may take machine lines out of a reply (a camera's {"point": ...}) and keep the person's words; default: all
      printReplies(options.onReply ? options.onReply(answer, line, source) : (answer.reply || [`ERR ${answer.message || 'no answer'}`]));
      return answer;
    }

    // ---- completion and the live hint: from the verb table
    function candidates(text) {
      const parts = text.split(' ');
      const last = parts[parts.length - 1], head = parts.slice(0, -1).join(' ');
      const pool = (verbs.complete ? verbs.complete(head, ctx()) : null) || (verbs.tree || {})[head] || [];
      return { head, last, list: pool.filter((p) => p.startsWith(last)) };
    }
    const commonPrefix = (a) => { if (!a.length) return ''; let p = a[0]; for (const s of a) while (!s.startsWith(p)) p = p.slice(0, -1); return p; };
    function renderHint() {
      const text = input.value;
      let h = verbs.hint ? verbs.hint(text, ctx(), esc) : '';
      if (h === null || h === undefined || h === '') {
        const c = candidates(text);
        if (c.list.length && c.list.length <= 14) h = c.list.map((x) => esc((c.head ? `${c.head} ` : '') + x)).join('   ');
        else if (c.list.length) h = `${c.list.length} matches: ${c.list.slice(0, 10).map(esc).join('  ')} …`;
      }
      hint.innerHTML = h || '';
    }
    function typed(line) {
      const word = line.split(/\s+/)[0];
      if (LOCAL.has(word)) {
        if (word === 'clear') { out.innerHTML = ''; lines.length = 0; lastEcho = null; return; }
        print(line, 'in');
        for (const l of (verbs.help ? verbs.help(ctx()) : [])) print(l, 'info');
        return;
      }
      if (options.onTyped && options.onTyped(line) === false) return; // the device's panel may handle a line itself
      send(line);
    }
    input.addEventListener('input', renderHint);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const line = input.value.trim(); input.value = ''; renderHint();
        if (!line) return;
        if (history[history.length - 1] !== line) { history.push(line); history = history.slice(-200); write(options.historyKey, history); }
        hIdx = history.length;
        typed(line);
      } else if (e.key === 'ArrowUp') { e.preventDefault(); if (hIdx > 0) { hIdx -= 1; input.value = history[hIdx]; renderHint(); } }
      else if (e.key === 'ArrowDown') { e.preventDefault(); if (hIdx < history.length) { hIdx += 1; input.value = history[hIdx] || ''; renderHint(); } }
      else if (e.key === 'Tab') {
        e.preventDefault();
        const c = candidates(input.value);
        if (c.list.length) { const p = c.list.length === 1 ? `${c.list[0]} ` : commonPrefix(c.list); input.value = (c.head ? `${c.head} ` : '') + p; renderHint(); }
      }
    });
    renderHint();
    return { el, input, print, printReplies, echo, count, send, setPrompt, renderHint, lines, post: (op, body, keepalive) => post(endpoint, op, body, keepalive) };
  }

  const CSS = `
.iocon { display: flex; flex-direction: column; min-height: 0; height: 100%; background: var(--io-surface-2, var(--io-surface)); }
.iocon-head { display: flex; align-items: center; gap: 8px; padding: 6px 10px; border-bottom: 1px solid var(--io-border); font-size: 12px; color: var(--io-muted); flex-wrap: wrap; }
.iocon-head b { color: var(--io-text-strong); }
.iocon-out { flex: 1 1 auto; overflow: auto; padding: 8px 10px; font-family: var(--io-font-mono); font-size: 12.5px; line-height: 1.5; min-height: 0; }
.iocon-out div { white-space: pre-wrap; word-break: break-word; }
.iocon-out .c-in { color: var(--io-text-strong); font-weight: 600; }
.iocon-out .c-in::before { content: "› "; color: var(--io-muted); font-weight: 400; }
.iocon-out .c-echo { color: var(--io-text-strong); }
.iocon-out .c-echo .tag { font: 600 10.5px var(--io-font-ui); border-radius: 3px; padding: 0 5px; margin-right: 6px; background: var(--io-text-strong); color: var(--io-surface); vertical-align: 1px; }
.iocon-out .c-echo .cnt { color: var(--io-muted); margin-left: 8px; }
.iocon-out .c-echo .why { color: var(--io-muted); margin-left: 8px; font: 11.5px var(--io-font-ui); }
.iocon-out .c-ok { color: var(--io-muted); }
.iocon-out .c-err { color: var(--io-error-text); }
.iocon-out .c-info { color: var(--io-muted); font: italic 12px var(--io-font-ui); }
.iocon-out .c-ev { color: var(--io-warn-text); font: 12px var(--io-font-ui); }
.iocon-in-row { display: flex; align-items: center; gap: 6px; border-top: 1px solid var(--io-border); padding: 6px 10px; background: var(--io-surface); }
.iocon-prompt { font-family: var(--io-font-mono); font-size: 12.5px; color: var(--io-muted); white-space: nowrap; }
.iocon-in-row input { flex: 1; min-width: 0; font-family: var(--io-font-mono); font-size: 13px; border: 0; outline: none; background: transparent; color: var(--io-text-strong); padding: 4px 0; }
.iocon-hint { padding: 4px 10px 8px; font-family: var(--io-font-mono); font-size: 11.5px; color: var(--io-muted); background: var(--io-surface); min-height: 34px; white-space: pre-wrap; }
.iocon-hint b { color: var(--io-text-strong); font-weight: 600; }
.iocon-hint .conv { color: var(--io-text); font-family: var(--io-font-ui); }
`;
  function injectCss() {
    if (typeof document === 'undefined' || document.querySelector('style[data-layout="iocon"]')) return;
    const style = document.createElement('style');
    style.dataset.layout = 'iocon';
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  root.IOConsole = { create: (options) => { injectCss(); return create(options); } };
})(typeof window !== 'undefined' ? window : globalThis);
