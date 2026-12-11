// The Command tab (docs/command-v1.md). Every device's Command panel is the same frame (Zach, 2026-12-10): the device's own GUI on the
// left, a console you type into on the right (IOConsole, web/detail/console.js, with the device's verb table from web/detail/verbs/),
// a draggable boundary between them. What differs per device is the PANEL (window.IOCommandPanels[<name>], named by the plugin's
// [console] panel): this file registers "servo" (moteus), proposal 1 "Dial + modes" of reports/command-page-moteus-2026-12-10.html
// with proposal 2's jog keys and saved positions, a signal generator (Step | Square | Sine | Chirp, streamed by the console process),
// and a "commanded vs measured" strip that shows only what is commanded: target vs measured position, and the board's torque
// against its limits, over the last 5 s. A camera's panel (realsense-viewer-style, OBSBOT adding a gimbal side panel) registers the same way.
//
// The host owns the board (io_diagnostics/command.py) and the console process owns the 50 Hz resend (docs/peps/0011): the page only
// says WHAT to stream. Its 10 Hz telemetry poll is its heartbeat; when it stops (tab hidden, closed, switched) the host stops the board
// within a second. STOP and Esc send d stop without needing the session. Every GUI action prints the exact line it sent, tagged GUI.
//
// d6.js draws `<div data-d6-cmd>` and calls IOCommandTab.mount / unmount; like the Log tab, d6 hands back the element's own HTML on every
// redraw, so morph keeps this DOM (the console, the dial, the caret) while the host's state ticks.
'use strict';
(function (root) {
  const KEYS = { w: 'io-diagnostics.command.gui-w', hist: 'io-diagnostics.command.history', ui: 'io-diagnostics.command.ui', saved: 'io-diagnostics.command.saved.' };
  const DEFAULT_W = 58;
  const POLL_MS = 100;
  const STREAM_HZ = 50;
  const PLOT_S = 5;

  // WHY try/catch on every access: private windows and blocked site data throw; the tab works without them
  const read = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch (_) { return fallback; } };
  const write = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* this page only */ } };
  const forget = (key) => { try { localStorage.removeItem(key); } catch (_) { /* nothing kept */ } };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const lim = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const fmt = (x, d = 4) => (x === null || x === undefined || Number.isNaN(x) ? 'nan' : String(+Number(x).toFixed(d)));
  const deg = (rev) => rev * 360;
  const rev = (dg) => dg / 360;
  const num = (text) => { const v = parseFloat(text); return Number.isFinite(v) ? v : NaN; };

  const Memory = new Map(); // the console's output survives a tab switch: kept per entity in this page's memory
  const Panels = root.IOCommandPanels = root.IOCommandPanels || {};
  let M = null; // the mounted tab

  // ============================================================================================ the shell (every device) ====
  async function open(m) {
    if (m.opening) return;
    m.opening = true;
    m.panel.status(m, 'Connecting…');
    try {
      const answer = await m.con.post('open', { path: m.path, confirm: true });
      if (M !== m) return;
      if (!answer.ok) { m.panel.status(m, 'Not connected'); m.con.print(`ERR could not open the console: ${answer.message || answer.refused}`, 'err'); return; }
      m.token = answer.token; m.info = answer.info || {}; m.seq = 0; m.samples = []; m.lostShown = false;
      m.panel.opened(m);
      if (!m.greeted) {
        m.greeted = true;
        // WHY a panel may word its own greeting: a camera is not a board (the default is moteus', unchanged)
        m.con.print(m.panel.greeting ? m.panel.greeting(m, answer) : `${answer.board}: console open on the ${m.backend === 'real' ? 'REAL board' : 'firmware twin (driver_moteus; nothing opens a port)'}. Type help, or use the GUI: every GUI action prints the line it sent, tagged GUI.`, 'info');
      } else m.con.print('console reopened', 'info');
      poll(m);
    } catch (error) { if (M === m) { m.panel.status(m, 'Not connected'); m.con.print(`ERR ${error.message}`, 'err'); } } finally { m.opening = false; }
  }
  function lost(message) {
    const m = M;
    if (!m) return;
    m.token = null;
    m.panel.dropStream(m);
    if (!m.lostShown) { m.lostShown = true; m.con.print(`session ended: ${message || 'the host stopped it'}. ${m.panel.lostNote || 'The board got d stop.'}`, 'ev'); }
    m.panel.status(m, 'Not connected');
    if (!document.hidden) setTimeout(() => { if (M === m && !m.token) open(m); }, 400);
  }
  async function poll(m) {
    if (M !== m || !m.token) return;
    clearTimeout(m.pollTimer);
    // WHY no poll while hidden: the poll IS the heartbeat, and a page nobody sees must let the host stop the board
    if (document.hidden) { m.pollTimer = setTimeout(() => poll(m), 250); return; }
    try {
      const answer = await m.con.post('poll', { path: m.path, token: m.token, since: m.seq });
      if (M !== m) return;
      if (answer.refused === 'NoCommandSession' || answer.refused === 'ConsoleExited') { lost(answer.message); return; }
      if (answer.ok) {
        for (const s of answer.samples || []) {
          m.seq = Math.max(m.seq, s.seq);
          if (s.note) m.con.print(`console: ${s.note}`, 'ev'); else m.panel.sample(m, s);
        }
        // a camera console's pictures: the poll names the newest of each; the panel fetches the ones it has not drawn (GET /command/frame)
        if (answer.frames && m.panel.frames) m.panel.frames(m, answer.frames);
      }
    } catch (_) { /* the next poll asks again */ }
    if (M === m && m.token) m.pollTimer = setTimeout(() => poll(m), POLL_MS);
  }
  // a GUI stream: the console process resends it at 50 Hz. The page sends a new line only when it changes, one request in flight, the
  // latest waiting (a fast drag never queues stale targets)
  function stream(m, line, key, why) {
    if (!m.token) return;
    m.stream = { line, key };
    m.con.echo(line, why, key);
    if (m.inflight) { m.pending = line; return; }
    pushStream(m, line);
  }
  async function pushStream(m, line) {
    m.inflight = true;
    try {
      const answer = await m.con.post('stream', { path: m.path, token: m.token, line, hz: STREAM_HZ });
      if (M !== m) return;
      if (answer.refused === 'NoCommandSession') { lost(answer.message); return; }
      const extra = (answer.reply || []).filter((r) => r !== 'OK');
      if (extra.length || !answer.ok) { m.con.printReplies(answer.reply || [`ERR ${answer.message || 'no answer'}`]); if (!answer.ok) m.stream = null; }
    } catch (error) { if (M === m) m.con.print(`ERR ${error.message}`, 'err'); } finally {
      m.inflight = false;
      if (M === m && m.pending && m.stream) { const next = m.pending; m.pending = null; pushStream(m, next); }
    }
  }
  async function stopNow(m, why = 'STOP') {
    m.panel.dropStream(m);
    m.con.echo(m.panel.stopLine || 'd stop', why);
    const answer = await m.con.post('stop', { path: m.path, token: m.token || '', why });
    if (M === m && !answer.ok) m.con.printReplies(answer.reply || [`ERR ${answer.message || 'no answer'}`]);
  }
  function wireSash(m) {
    const sash = m.root.querySelector('[data-cmd-sash]'), split = m.root.querySelector('[data-cmd-split]');
    const set = (pct) => split.style.setProperty('--cmd-gui-w', `${pct}%`);
    set(read(KEYS.w, DEFAULT_W));
    let drag = false;
    sash.addEventListener('pointerdown', (e) => { if (e.button !== 0) return; drag = true; sash.setPointerCapture(e.pointerId); m.root.classList.add('resizing'); e.preventDefault(); });
    sash.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const r = split.getBoundingClientRect();
      const pct = Math.round(lim((e.clientX - r.left) / r.width * 100, 30, 78) * 10) / 10;
      set(pct); write(KEYS.w, pct);
    });
    const end = () => { drag = false; m.root.classList.remove('resizing'); };
    sash.addEventListener('pointerup', end); sash.addEventListener('pointercancel', end);
    sash.addEventListener('dblclick', () => { set(DEFAULT_W); forget(KEYS.w); });
    sash.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      e.preventDefault();
      const pct = lim(read(KEYS.w, DEFAULT_W) + (e.key === 'ArrowRight' ? 2 : -2), 30, 78); set(pct); write(KEYS.w, pct);
    });
  }
  // WHY measured, not a fixed height: the strips above the split (status, commanded vs measured) must stay on screen while the GUI and
  // the console scroll inside their own panes, whatever the entity header's height
  function fit(m) {
    const split = m.root.querySelector('[data-cmd-split]');
    if (!split || window.innerWidth <= 820) { if (split) split.style.height = ''; return; }
    let scroller = split.parentElement;
    while (scroller && scroller !== document.body && !/(auto|scroll)/.test(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement;
    if (scroller === document.body) scroller = null;
    const top = split.getBoundingClientRect().top + (scroller ? scroller.scrollTop : 0) - (scroller ? scroller.getBoundingClientRect().top : 0);
    const room = (scroller ? scroller.clientHeight : window.innerHeight) - top - 12;
    const want = `${Math.max(300, Math.round(room))}px`;
    if (split.style.height !== want) split.style.height = want;
  }
  function frame(m) {
    if (M !== m) return;
    if (!document.hidden && m.root.isConnected) { if (!m.fitted || m.fitted !== window.innerHeight * 10000 + window.innerWidth) { fit(m); m.fitted = window.innerHeight * 10000 + window.innerWidth; } m.panel.frame(m); }
    m.raf = requestAnimationFrame(() => frame(m));
  }
  const onKey = (e) => {
    if (!M || e.key !== 'Escape' || !M.root.isConnected) return;
    if (document.querySelector('.modal, [role="dialog"][open]')) return; // a dialog's Esc is the dialog's
    e.preventDefault(); stopNow(M, 'Esc');
  };
  const onHide = () => { if (M && M.token) M.con.post('close', { path: M.path, token: M.token }, true).catch(() => {}); };
  const onVisible = () => { if (M && !document.hidden) { if (M.token) poll(M); else open(M); } };

  function mount(el, entity) {
    if (M && M.el === el && M.path === entity.path) return;
    unmount();
    injectCss();
    const panel = Panels[entity.panel || 'servo'];
    if (!panel) { el.innerHTML = `<div class="muted">No Command panel named ${esc(entity.panel)} is loaded.</div>`; return; }
    const kept = Memory.get(entity.path) || { lines: [], greeted: false };
    const m = { el, path: entity.path, backend: entity.backend || 'firmware_twin', name: entity.name || 'board', panel, greeted: kept.greeted,
      samples: [], seq: 0, latest: null, info: {}, token: null, stream: null, pending: null, inflight: false };
    m.con = root.IOConsole.create({
      verbs: (root.IOConsoleVerbs || {})[entity.verbs] || {}, prompt: m.name, historyKey: KEYS.hist, lines: kept.lines,
      session: () => ({ path: m.path, token: m.token }), onLost: lost, context: () => panel.context(m),
      onTyped: (line) => panel.typed(m, line),
      onReply: panel.reply ? (answer, line, source) => panel.reply(m, answer, line, source) : null,
    });
    el.innerHTML = `<div class="cmd" data-cmd>${panel.html(m)}<div class="cmd-split" data-cmd-split><div class="cmd-gui" data-cmd-gui>${panel.gui(m)}</div>`
      + '<div class="cmd-sash" data-cmd-sash role="separator" aria-orientation="vertical" tabindex="0" title="Drag to resize; double-click to reset"></div>'
      + '<div class="cmd-term" data-cmd-term></div></div></div>';
    m.root = el.querySelector('[data-cmd]');
    m.root.querySelector('[data-cmd-term]').appendChild(m.con.el);
    m.con.el.querySelector('.iocon-out').scrollTop = 1e9;
    M = m;
    m.api = { stream: (line, key, why) => stream(m, line, key, why), stop: (why) => stopNow(m, why), send: (line, opts) => m.con.send(line, opts),
      // a camera console's latest picture `name` (docs/command-v1.md "Pictures"); the token ties it to this session
      frameUrl: (name, seq) => `/api/v1/command/frame?path=${encodeURIComponent(m.path)}&token=${encodeURIComponent(m.token || '')}&name=${encodeURIComponent(name)}&seq=${seq || 0}` };
    panel.wire(m);
    wireSash(m);
    document.addEventListener('keydown', onKey);
    window.addEventListener('pagehide', onHide);
    document.addEventListener('visibilitychange', onVisible);
    open(m);
    m.raf = requestAnimationFrame(() => frame(m));
  }
  function unmount() {
    const m = M;
    if (!m) return;
    M = null;
    cancelAnimationFrame(m.raf); clearTimeout(m.pollTimer);
    Memory.set(m.path, { lines: m.con.lines, greeted: m.greeted });
    // WHY close at once: leaving the tab ends the session with a stop now, not a second later when the lease runs out
    if (m.token) m.con.post('close', { path: m.path, token: m.token }, true).catch(() => {});
    document.removeEventListener('keydown', onKey);
    window.removeEventListener('pagehide', onHide);
    document.removeEventListener('visibilitychange', onVisible);
  }

  // ============================================================================================ the servo panel (moteus) ====
  const MODE_NAME = { 0: 'Stopped', 1: 'Fault', 10: 'Position', 11: 'Timeout', 12: 'Zero velocity', 15: 'Brake' };
  const FAULT_NAME = {
    0: 'no fault', 34: 'Over voltage', 38: 'Over temperature', 39: 'Started outside the position limits', 40: 'Under voltage',
    41: 'Config changed while moving', 45: 'Stop position is no longer supported', 47: 'BEMF feedforward needs an accel limit',
    48: 'Invalid position limits', 49: 'Position error too large', 50: 'Velocity error too large',
    96: 'Limited: max velocity', 99: 'Limited: max current', 100: 'Limited: FET temperature', 102: 'Limited: max torque',
    103: 'Limited: position bounds',
  };
  const STEPS = [0.1, 1, 10, 45, 90];
  const WAVES = ['step', 'square', 'sine', 'chirp'];
  const UNITS = { maxTq: (v) => `${v.toFixed(2)} N·m`, kp: (v) => `×${v.toFixed(2)}`, kd: (v) => `×${v.toFixed(2)}`, vlim: (v) => `${v} °/s`,
    alim: (v) => `${v} °/s²`, vel: (v) => `${v} °/s`, tq: (v) => `${v.toFixed(2)} N·m` };
  const conf = (m) => (m.info && m.info.conf) || {};

  const servo = {
    html(m) {
      const real = m.backend === 'real';
      const pillTitle = real ? 'Commands go to the real board on its CAN-FD adapter' : "driver_moteus' firmware twin (seeded from CAN 11's 2026-11-15 config dump); nothing opens a port";
      return `<div class="cmd-strip">
    <span class="cmd-mode" data-cmd-mode>Connecting…</span>
    <div class="cmd-read"><span class="l">Position</span><span class="v" data-cmd-r="pos">—</span></div>
    <div class="cmd-read"><span class="l">Velocity</span><span class="v" data-cmd-r="vel">—</span></div>
    <div class="cmd-read"><span class="l">Torque</span><span class="v" data-cmd-r="tq">—</span></div>
    <div class="cmd-read"><span class="l">Bus</span><span class="v" data-cmd-r="v">—</span></div>
    <div class="cmd-read"><span class="l">FET</span><span class="v" data-cmd-r="temp">—</span></div>
    <div class="cmd-read" data-cmd-wdbox title="Time left before the board's watchdog (servo.default_timeout_s) stops obeying the last command"><span class="l">Watchdog</span><div class="cmd-wd"><i data-cmd-wd></i></div></div>
    <span class="cmd-fault" data-cmd-fault></span>
    <span class="cmd-grow"></span>
    <span class="cmd-pill" data-cmd-pill title="${esc(pillTitle)}">${real ? 'real board' : 'firmware twin'}</span>
    <button class="cmd-clear" data-cmd-clear hidden title="Timeout and Fault are left only by a stop: sends d stop">Clear (d stop)</button>
    <button class="cmd-stop" data-cmd-stop title="Sends d stop. Esc works anywhere on this tab.">STOP <small>Esc</small></button>
  </div>
  <div class="cmd-cvm" title="Only what is commanded: the target against the measured position, and the board's torque against its limits">
    <div class="cmd-cvm-head"><b>Commanded vs measured</b> · last ${PLOT_S} s
      <span class="cmd-legend"><span><i class="c-target"></i>commanded</span><span><i class="c-ctrl"></i>board's trajectory</span><span><i class="c-pos"></i>measured</span><span><i class="c-tq"></i>torque</span><span><i class="c-lim"></i>max torque (command)</span><span><i class="c-cap"></i>current limit</span><span><i class="c-band"></i>Timeout / Fault</span></span></div>
    <canvas class="cmd-plot" data-cmd-plot></canvas>
  </div>`;
    },
    gui() {
      return `<div class="cmd-p1">
        <div class="cmd-dialcol">
          <svg class="cmd-dial" data-cmd-dial viewBox="-120 -120 240 240" tabindex="0" role="slider" aria-label="Target position (degrees)"></svg>
          <div class="cmd-dial-read" data-cmd-dread></div>
          <div class="cmd-live"><button class="cmd-switch" data-cmd-live role="switch" aria-label="Live resend"></button><span><b>Live</b> resend ${STREAM_HZ} Hz while on <span class="cmd-muted cmd-small">(off: one line per release; the 0.1 s watchdog then trips)</span></span></div>
          <div class="cmd-small cmd-muted" data-cmd-limits></div>
        </div>
        <div>
          <h4>Mode</h4>
          <div class="cmd-seg" data-cmd-modes><button data-m="pos">Position</button><button data-m="vel">Velocity</button><button data-m="tq">Torque</button></div>
          <div data-cmd-modectl></div>
          <h4>Always</h4>
          <div class="cmd-ctl"><label for="cmd-maxTq">Max torque</label><input type="range" id="cmd-maxTq" data-k="maxTq" min="0.05" max="3" step="0.05"><output data-o="maxTq"></output><span class="key" data-cmd-tqkey>3rd argument</span></div>
          <div class="cmd-row">
            <button class="cmd-btn" data-cmd-go>Send now</button>
            <button class="cmd-btn" data-cmd-limp title="d stop: no torque, the shaft is free">Let go (d stop)</button>
            <button class="cmd-btn" data-cmd-hold title="d pos nan 0 <max>: hold where it is">Hold here</button>
            <button class="cmd-btn cmd-tune" data-cmd-tune title="The step-response scope with rise time and overshoot (proposal 3): not built yet">Tune…</button>
          </div>
        </div>
      </div>
      <h4>Signal <span class="cmd-muted cmd-small cmd-plain">streamed by the console at ${STREAM_HZ} Hz around where the joint is; prints its gen line</span></h4>
      <div class="cmd-row cmd-gen">
        <div class="cmd-seg" data-cmd-waves>${WAVES.map((w) => `<button data-w="${w}">${w[0].toUpperCase()}${w.slice(1)}</button>`).join('')}</div>
        <label class="cmd-field">Amplitude <input type="number" data-g="amp" min="0.5" max="180" step="0.5"> °</label>
        <label class="cmd-field">Frequency <input type="number" data-g="hz" min="0.1" max="20" step="0.1"> Hz</label>
        <button class="cmd-btn cmd-primary" data-cmd-run>Run</button>
      </div>
      <h4>Jog <span class="cmd-muted cmd-small cmd-plain">the dial's keyboard too: ← → one step, Shift ×10</span></h4>
      <div class="cmd-row cmd-jog">
        <div class="cmd-seg" data-cmd-steps>${STEPS.map((v) => `<button data-v="${v}">${v}°</button>`).join('')}</div>
        <button class="cmd-btn" data-j="-10">−10×</button><button class="cmd-btn" data-j="-1">−1×</button>
        <button class="cmd-btn" data-j="1">+1×</button><button class="cmd-btn" data-j="10">+10×</button>
        <button class="cmd-btn" data-cmd-zero title="Go to 0°">Go 0°</button>
      </div>
      <h4>Saved positions <span class="cmd-muted cmd-small cmd-plain">a script: each row is the line it streams</span></h4>
      <ul class="cmd-wps" data-cmd-wps></ul>
      <div class="cmd-row"><button class="cmd-btn" data-cmd-save>Save here</button><button class="cmd-btn" data-cmd-play>Play in order</button><button class="cmd-btn" data-cmd-copy>Copy as script</button><button class="cmd-btn" data-cmd-wclear>Clear</button></div>`;
    },
    context(m) { return { keys: (m.info && m.info.keys) || [], conf: conf(m), maxTorque: m.info && m.info.max_output_torque_nm }; },
    status(m, text) { if (m.modeEl) { m.modeEl.textContent = text; m.modeEl.dataset.kind = ''; } },
    dropStream(m) { m.stream = null; m.pending = null; m.playing = null; if (m.genRunning) { m.genRunning = false; servo.renderRun(m); } },
    // a typed line: d / gen lines take over from the GUI's stream (the console process ends it too)
    typed(m, line) {
      if (m.stream && /^(d|gen) /.test(line)) m.con.print('GUI stream ended: a typed command takes over', 'info');
      if (/^(d|gen) /.test(line)) servo.dropStream(m);
      if (/^gen (step|square|sine|chirp)/.test(line)) { m.genRunning = true; servo.renderRun(m); }
      return true;
    },
    opened(m) {
      const c = conf(m);
      m.bounds = [Number.isFinite(c['servopos.position_min']) ? deg(c['servopos.position_min']) : -Infinity,
        Number.isFinite(c['servopos.position_max']) ? deg(c['servopos.position_max']) : Infinity];
      m.limitsEl.innerHTML = `Drag the knob, or focus the dial: ← → one jog step (Shift ×10). Limits ${Number.isFinite(m.bounds[0]) ? m.bounds[0] : '−∞'}° … ${Number.isFinite(m.bounds[1]) ? m.bounds[1] : '∞'}° (<code>servopos</code>).`;
      const capped = m.info.max_output_torque_nm;
      m.tqKey.textContent = `3rd argument${capped ? `; the ${fmt(c['servo.max_current_A'], 2)} A current limit caps it at ${capped.toFixed(2)} N·m` : ''}`;
      servo.renderMode(m); servo.renderWps(m);
    },
    sample(m, s) {
      const prev = m.latest;
      if (!prev && Number.isFinite(s.pos)) m.target = Math.round(deg(s.pos) * 10) / 10; // the dial's knob starts where the joint is
      m.latest = s;
      m.samples.push(s);
      if (prev && prev.mode !== s.mode) {
        if (s.mode === 11) m.con.print(`board: watchdog expired, no command for ${fmt(conf(m)['servo.default_timeout_s'], 3)} s (servo.default_timeout_s) → Timeout (mode 11). It ignores d pos until d stop.`, 'ev');
        else if (s.mode === 1) {
          m.con.print(`board: Fault (mode 1): ${FAULT_NAME[s.fault] || 'code'} (fault ${s.fault}). Send d stop to clear.`, 'ev');
          // WHY say how out: fault 39 refuses every position command while the joint sits outside servopos, and the dial cannot reach it
          if (s.fault === 39) m.con.print(`the joint is at ${fmt(deg(s.pos), 1)}°, outside servopos (${m.bounds[0]}° … ${m.bounds[1]}°): a d pos with b1 ignores the bounds, e.g. d pos 0 0 2 b1 v0.5 a2`, 'info');
        }
      }
      if (s.stream) m.con.count(s.stream.line, s.stream.sent);
      if (m.genRunning && prev && prev.stream && !s.stream) { m.genRunning = false; servo.renderRun(m); }
      const cut = s.t - PLOT_S - 1;
      while (m.samples.length && m.samples[0].t < cut) m.samples.shift();
    },

    // ---- the GUI's lines
    lineFor(m, targetDeg = m.target) {
      const s = m.ui, T = fmt(s.maxTq, 2);
      if (s.mode === 'vel') return `d pos nan ${fmt(rev(s.vel))} ${T}`;
      // WHY i0 too: CAN 11's ki is 16000, so a torque line that leaves the integrator on is not a torque line
      if (s.mode === 'tq') return `d pos nan 0 ${T} p0 d0 i0 f${fmt(s.tq, 2)}`;
      let l = `d pos ${fmt(rev(targetDeg))} 0 ${T}`;
      if (s.kp !== 1) l += ` p${fmt(s.kp, 2)}`;
      if (s.kd !== 1) l += ` d${fmt(s.kd, 2)}`;
      if (s.smooth) l += ` v${fmt(rev(s.vlim))} a${fmt(rev(s.alim))}`;
      return l;
    },
    // Timeout and Fault are left only by a stop: the GUI clears them first, and says so. WHY one shared promise: a drag fires many
    // commits; each must wait for the same d stop, or a stream sent before it lands is ended by it (the console's stop ends its stream)
    clearFirst(m) {
      if (m.clearing) return m.clearing;
      // WHY a short quiet time after the stop: samples taken before it landed still say Timeout, and must not trigger a second stop
      // (which would end the stream this commit is about to start)
      if (!(m.latest && (m.latest.mode === 11 || m.latest.mode === 1)) || performance.now() < (m.clearedUntil || 0)) return Promise.resolve();
      m.con.echo('d stop', 'clears Timeout/Fault first');
      m.clearing = m.con.post('stop', { path: m.path, token: m.token || '', why: 'clears Timeout/Fault first' }).catch(() => {})
        .finally(() => { m.clearing = null; m.clearedUntil = performance.now() + 500; });
      return m.clearing;
    },
    async commit(m, why) {
      write(KEYS.ui, m.ui);
      if (m.genRunning) { m.genRunning = false; servo.renderRun(m); }
      await servo.clearFirst(m);
      if (m.ui.live) m.api.stream(servo.lineFor(m), `g${m.gesture}`, why);
      else { m.stream = null; m.api.send(servo.lineFor(m), { source: 'gui', why }); }
    },
    measured(m) { return m.latest && m.latest.pos !== null ? deg(m.latest.pos) : 0; },
    clamp(m, v) { return Math.round(lim(v, m.bounds[0], m.bounds[1]) * 10) / 10; },
    goTo(m, toDeg, why) {
      if (m.ui.mode !== 'pos') { m.ui.mode = 'pos'; servo.renderMode(m); }
      m.target = servo.clamp(m, toDeg); m.gesture += 1;
      servo.commit(m, why);
    },
    jog(m, mult) {
      const streaming = m.stream && m.latest && m.latest.mode === 10 && m.ui.mode === 'pos';
      const base = streaming ? m.target : servo.measured(m);
      const step = m.ui.step * mult;
      servo.goTo(m, base + step, `jog ${step > 0 ? '+' : '−'}${fmt(Math.abs(step), 1)}°`);
    },
    async runGen(m) {
      if (m.genRunning) { m.genRunning = false; servo.renderRun(m); m.stream = null; m.api.send('gen stop', { source: 'gui', why: 'Stop signal' }); return; }
      const g = m.ui.gen;
      const line = `gen ${g.wave} ${fmt(rev(g.amp))} ${fmt(g.hz, 2)} ${fmt(m.ui.maxTq, 2)}`;
      write(KEYS.ui, m.ui);
      m.stream = null; m.pending = null;
      await servo.clearFirst(m);
      m.genRunning = true; servo.renderRun(m);
      const answer = await m.api.send(line, { source: 'gui', why: `${g.wave} ${g.amp}° ${g.hz} Hz` });
      if (!answer || !answer.ok) { m.genRunning = false; servo.renderRun(m); }
    },
    renderRun(m) { const b = m.root && m.root.querySelector('[data-cmd-run]'); if (b) { b.textContent = m.genRunning ? 'Stop' : 'Run'; b.classList.toggle('cmd-primary', !m.genRunning); } },

    // ---- rendering the controls
    renderMode(m) {
      const s = m.ui;
      m.root.querySelectorAll('[data-cmd-modes] button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.m === s.mode)));
      const mc = m.root.querySelector('[data-cmd-modectl]');
      const c = conf(m);
      if (s.mode === 'pos') mc.innerHTML = `
        <div class="cmd-ctl"><label>Stiffness ×</label><input type="range" data-k="kp" min="0" max="1" step="0.05"><output data-o="kp"></output><span class="key">p&lt;kp scale&gt; · 1 = servo.pid_position.kp (${fmt(c['servo.pid_position.kp'], 2)})</span></div>
        <div class="cmd-ctl"><label>Damping ×</label><input type="range" data-k="kd" min="0" max="1" step="0.05"><output data-o="kd"></output><span class="key">d&lt;kd scale&gt; · 1 = servo.pid_position.kd (${fmt(c['servo.pid_position.kd'], 2)})</span></div>
        <div class="cmd-ctl"><label><input type="checkbox" data-cmd-smooth> Smooth move</label><span class="cmd-small cmd-muted">the board plans a trapezoid: v&lt;limit&gt; a&lt;limit&gt;</span><span></span></div>
        <div class="cmd-ctl"><label>Speed limit</label><input type="range" data-k="vlim" min="10" max="720" step="10"><output data-o="vlim"></output></div>
        <div class="cmd-ctl"><label>Accel limit</label><input type="range" data-k="alim" min="90" max="7200" step="90"><output data-o="alim"></output></div>`;
      else if (s.mode === 'vel') mc.innerHTML = `
        <div class="cmd-ctl"><label>Velocity</label><input type="range" data-k="vel" min="-720" max="720" step="5"><output data-o="vel"></output><span class="key">d pos nan &lt;velocity&gt; … (position nan = track the velocity)</span></div>
        <div class="cmd-small cmd-muted">The dial shows where it is; dragging it switches back to Position.</div>`;
      else mc.innerHTML = `
        <div class="cmd-ctl"><label>Torque</label><input type="range" data-k="tq" min="-2" max="2" step="0.05"><output data-o="tq"></output><span class="key">d pos nan 0 &lt;max&gt; p0 d0 i0 f&lt;torque&gt; (loop off, feedforward only)</span></div>
        <div class="cmd-small cmd-muted">Free shaft: it spins up until friction balances it; the position bounds derate the current past them.</div>`;
      servo.bindRanges(m);
    },
    bindRanges(m) {
      const s = m.ui;
      for (const el of m.root.querySelectorAll('input[type=range][data-k]')) {
        const k = el.dataset.k, out = m.root.querySelector(`[data-o="${k}"]`);
        el.value = s[k]; out.textContent = UNITS[k](+s[k]);
        el.oninput = () => {
          s[k] = +el.value; out.textContent = UNITS[k](s[k]);
          if (m.stream || k === 'vel' || k === 'tq') { if (!m.stream) m.gesture += 1; servo.commit(m, ''); } else write(KEYS.ui, s);
        };
      }
      const sm = m.root.querySelector('[data-cmd-smooth]');
      if (sm) { sm.checked = s.smooth; sm.onchange = () => { s.smooth = sm.checked; write(KEYS.ui, s); }; }
    },
    renderSeg(m) {
      m.root.querySelectorAll('[data-cmd-steps] button').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.v === m.ui.step)));
      m.root.querySelectorAll('[data-cmd-waves] button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.w === m.ui.gen.wave)));
    },
    renderWps(m) {
      const ul = m.root.querySelector('[data-cmd-wps]');
      if (!m.saved.length) { ul.innerHTML = '<li class="empty">Nothing saved. Move somewhere, then Save here.</li>'; return; }
      const asPos = { ...m, ui: { ...m.ui, mode: 'pos' } };
      ul.innerHTML = m.saved.map((a, i) => `<li class="${m.playing && m.playing.i === i ? 'now' : ''}"><span class="ang">${a.toFixed(1)}°</span><code>${esc(servo.lineFor(asPos, a))}</code><button class="cmd-btn" data-wgo="${i}">Go</button><button class="cmd-x" data-wdel="${i}" title="Remove" aria-label="Remove">✕</button></li>`).join('');
    },

    // ---- the dial
    buildDial(m) {
      const NS = 'http://www.w3.org/2000/svg', dial = m.dial;
      dial.innerHTML = '';
      const mk = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); dial.appendChild(e); return e; };
      mk('circle', { r: 100, class: 'd-face' });
      for (let a = 0; a < 360; a += 10) {
        const r1 = a % 90 === 0 ? 84 : a % 30 === 0 ? 88 : 93, th = (a - 90) * Math.PI / 180;
        mk('line', { x1: r1 * Math.cos(th), y1: r1 * Math.sin(th), x2: 98 * Math.cos(th), y2: 98 * Math.sin(th), class: a % 90 === 0 ? 'd-tick big' : 'd-tick' });
      }
      for (const a of [0, 90, 180, 270]) { const th = (a - 90) * Math.PI / 180; const t = mk('text', { x: 72 * Math.cos(th), y: 72 * Math.sin(th) + 4, 'text-anchor': 'middle', class: 'd-label' }); t.textContent = `${a}°`; }
      m.ctrlNeedle = mk('line', { x1: 0, y1: 0, x2: 0, y2: -70, class: 'd-ctrl' });
      m.needle = mk('line', { x1: 0, y1: 0, x2: 0, y2: -80, class: 'd-needle' });
      mk('circle', { r: 7, class: 'd-hub' });
      m.knob = mk('circle', { r: 9, cx: 0, cy: -100, class: 'd-knob' });
      m.turnTxt = mk('text', { x: 0, y: 32, 'text-anchor': 'middle', class: 'd-label' });
    },
    wireDial(m) {
      const dial = m.dial;
      const angleAt = (e) => { const r = dial.getBoundingClientRect(); const x = e.clientX - r.left - r.width / 2, y = e.clientY - r.top - r.height / 2; return (Math.atan2(y, x) * 180 / Math.PI + 90 + 360) % 360; };
      let dragging = false, prevA = 0;
      const moveTo = (e, first) => {
        const a = angleAt(e);
        if (first) { // the first touch jumps to where you grabbed, in the current turn
          const base = Math.floor(m.target / 360) * 360; let cand = base + a;
          if (cand - m.target > 180) cand -= 360; if (m.target - cand > 180) cand += 360;
          m.target = servo.clamp(m, cand);
        } else {
          let d = a - prevA; if (d > 180) d -= 360; if (d < -180) d += 360;
          m.target = servo.clamp(m, m.target + d);
        }
        prevA = a;
        if (m.ui.live) servo.commit(m, 'dial');
      };
      dial.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        dragging = true; dial.classList.add('drag'); dial.setPointerCapture(e.pointerId); m.gesture += 1;
        if (m.ui.mode !== 'pos') { m.ui.mode = 'pos'; servo.renderMode(m); }
        if (!(m.latest && m.latest.mode === 10 && m.stream)) m.target = Math.round(servo.measured(m) * 10) / 10;
        prevA = angleAt(e); moveTo(e, true);
      });
      dial.addEventListener('pointermove', (e) => { if (dragging) moveTo(e, false); });
      const end = () => { if (!dragging) return; dragging = false; dial.classList.remove('drag'); if (!m.ui.live) servo.commit(m, 'dial (one line)'); };
      dial.addEventListener('pointerup', end); dial.addEventListener('pointercancel', end);
      dial.addEventListener('keydown', (e) => {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
        e.preventDefault();
        servo.jog(m, (e.shiftKey ? 10 : 1) * (e.key === 'ArrowRight' ? 1 : -1));
      });
    },

    wire(m) {
      const q = (sel) => m.root.querySelector(sel);
      const ui = { mode: 'pos', live: true, maxTq: 2, smooth: false, vlim: 180, alim: 720, kp: 1, kd: 1, vel: 90, tq: 0.15, step: 10, ...read(KEYS.ui, {}) };
      ui.gen = { wave: 'sine', amp: 20, hz: 1, ...(ui.gen || {}) };
      Object.assign(m, { ui, target: 0, gesture: 0, saved: read(KEYS.saved + m.path, []), bounds: [-Infinity, Infinity], playing: null, genRunning: false });
      m.modeEl = q('[data-cmd-mode]'); m.faultEl = q('[data-cmd-fault]'); m.wd = q('[data-cmd-wd]'); m.wdBox = q('[data-cmd-wdbox]');
      m.clearBtn = q('[data-cmd-clear]'); m.dial = q('[data-cmd-dial]'); m.dread = q('[data-cmd-dread]'); m.plot = q('[data-cmd-plot]');
      m.limitsEl = q('[data-cmd-limits]'); m.tqKey = q('[data-cmd-tqkey]');
      m.reads = Object.fromEntries([...m.root.querySelectorAll('[data-cmd-r]')].map((el) => [el.dataset.cmdR, el]));
      servo.buildDial(m); servo.wireDial(m);
      servo.renderMode(m); servo.renderSeg(m); servo.renderWps(m);
      for (const input of m.root.querySelectorAll('[data-g]')) {
        input.value = ui.gen[input.dataset.g];
        input.onchange = () => { const v = num(input.value); if (Number.isFinite(v)) { ui.gen[input.dataset.g] = v; write(KEYS.ui, ui); } };
      }
      const live = q('[data-cmd-live]');
      const renderLive = () => live.setAttribute('aria-checked', String(ui.live));
      renderLive();
      live.onclick = () => { ui.live = !ui.live; renderLive(); write(KEYS.ui, ui); if (!ui.live) m.stream = null; };
      const savedKey = KEYS.saved + m.path;
      m.root.addEventListener('click', (e) => {
        const t = e.target instanceof Element ? e.target : null;
        if (!t || t.closest('.iocon')) return;
        const mode = t.closest('[data-cmd-modes] button');
        if (mode) { ui.mode = mode.dataset.m; m.gesture += 1; servo.renderMode(m); if (ui.mode !== 'pos') servo.commit(m, `mode: ${mode.textContent}`); else write(KEYS.ui, ui); return; }
        const stepBtn = t.closest('[data-cmd-steps] button');
        if (stepBtn) { ui.step = +stepBtn.dataset.v; servo.renderSeg(m); write(KEYS.ui, ui); return; }
        const wave = t.closest('[data-cmd-waves] button');
        if (wave) { ui.gen.wave = wave.dataset.w; servo.renderSeg(m); write(KEYS.ui, ui); return; }
        const j = t.closest('[data-j]');
        if (j) { servo.jog(m, +j.dataset.j); return; }
        if (t.closest('[data-cmd-stop]')) { m.api.stop('STOP'); return; }
        if (t.closest('[data-cmd-clear]')) { m.api.stop('Clear'); return; }
        if (t.closest('[data-cmd-run]')) { servo.runGen(m); return; }
        if (t.closest('[data-cmd-zero]')) { servo.goTo(m, 0, 'Go 0°'); return; }
        if (t.closest('[data-cmd-go]')) { m.gesture += 1; servo.commit(m, 'Send now'); return; }
        if (t.closest('[data-cmd-limp]')) { servo.dropStream(m); m.api.send('d stop', { source: 'gui', why: 'Let go' }); return; }
        if (t.closest('[data-cmd-hold]')) {
          if (ui.mode !== 'pos') { ui.mode = 'pos'; servo.renderMode(m); }
          m.target = Math.round(servo.measured(m) * 10) / 10; m.gesture += 1;
          const l = `d pos nan 0 ${fmt(ui.maxTq, 2)}`;
          if (ui.live) m.api.stream(l, `h${m.gesture}`, 'Hold here'); else m.api.send(l, { source: 'gui', why: 'Hold here' });
          return;
        }
        if (t.closest('[data-cmd-tune]')) { m.con.print('Tune: the step-response scope (rise time, overshoot, settling; proposal 3) opens here; not built yet. Signal above streams the same waves.', 'info'); return; }
        if (t.closest('[data-cmd-save]')) { m.saved.push(Math.round(servo.measured(m) * 10) / 10); write(savedKey, m.saved); servo.renderWps(m); return; }
        if (t.closest('[data-cmd-wclear]')) { m.saved = []; write(savedKey, m.saved); servo.renderWps(m); return; }
        if (t.closest('[data-cmd-play]')) { if (!m.saved.length) return; servo.goTo(m, m.saved[0], 'play #1'); m.playing = { i: 0, since: null }; servo.renderWps(m); return; }
        if (t.closest('[data-cmd-copy]')) {
          const asPos = { ...m, ui: { ...ui, mode: 'pos' } };
          const text = m.saved.map((a) => servo.lineFor(asPos, a)).join('\n');
          try { navigator.clipboard.writeText(text); } catch (_) { /* the console shows it anyway */ }
          m.con.print(`copied ${m.saved.length} lines:\n${text}`, 'info');
          return;
        }
        const wgo = t.closest('[data-wgo]');
        if (wgo) { servo.goTo(m, m.saved[+wgo.dataset.wgo], `saved #${+wgo.dataset.wgo + 1}`); return; }
        const wdel = t.closest('[data-wdel]');
        if (wdel) { m.saved.splice(+wdel.dataset.wdel, 1); write(savedKey, m.saved); servo.renderWps(m); }
      });
    },

    // ---- drawing, once per animation frame
    frame(m) { servo.drawStrip(m); servo.drawDial(m); servo.drawPlot(m); servo.playStep(m); },
    drawStrip(m) {
      const s = m.latest;
      if (!s || !m.token) return;
      m.modeEl.textContent = `${MODE_NAME[s.mode] || 'Mode'} (mode ${s.mode})`;
      m.modeEl.dataset.kind = s.mode === 1 ? 'bad' : s.mode === 11 ? 'warn' : [10, 12, 15].includes(s.mode) ? 'active' : '';
      const r = m.reads;
      r.pos.textContent = `${fmt(deg(s.pos), 1)}°`;
      r.vel.textContent = `${fmt(deg(s.vel), 0)} °/s`;
      r.tq.textContent = `${(s.tq || 0).toFixed(2)} N·m`;
      r.v.textContent = s.v === null ? '—' : `${s.v.toFixed(1)} V`;
      r.temp.textContent = s.temp === null ? '—' : `${s.temp.toFixed(0)} °C`;
      const f = s.fault;
      m.faultEl.textContent = f ? `${FAULT_NAME[f] || 'fault'} (fault ${f})` : s.mode === 11 ? 'watchdog expired: needs d stop' : 'no fault';
      m.faultEl.className = `cmd-fault${s.mode === 1 ? ' bad' : (f >= 96 || s.mode === 11) ? ' warn' : ''}`;
      const dto = conf(m)['servo.default_timeout_s'] || 0.1;
      if (s.mode === 10 && s.timeout === null) { m.wd.style.width = '100%'; m.wd.dataset.kind = 'none'; m.wdBox.title = 'No watchdog on this command (tnan)'; }
      else if (s.mode === 10) { m.wd.style.width = `${100 * lim(s.timeout / Math.max(dto, 1e-3), 0, 1)}%`; m.wd.dataset.kind = ''; m.wdBox.title = `${fmt(s.timeout, 3)} s left before the watchdog`; }
      else m.wd.style.width = '0%';
      m.clearBtn.hidden = !(s.mode === 1 || s.mode === 11);
      m.con.setPrompt(s.rt !== undefined && s.rt < 0.9 ? `${m.name} (twin at ${s.rt.toFixed(2)}× real time)` : m.name);
    },
    drawDial(m) {
      const p = m.latest ? deg(m.latest.pos) : 0;
      const c = m.latest && m.latest.cpos !== null && m.latest.mode === 10 ? deg(m.latest.cpos) : NaN;
      m.needle.setAttribute('transform', `rotate(${p.toFixed(2)})`);
      m.knob.setAttribute('transform', `rotate(${m.target.toFixed(2)})`);
      if (Number.isFinite(c)) { m.ctrlNeedle.style.display = ''; m.ctrlNeedle.setAttribute('transform', `rotate(${c.toFixed(2)})`); } else m.ctrlNeedle.style.display = 'none';
      const turns = Math.trunc(p / 360);
      m.turnTxt.textContent = turns ? `${turns > 0 ? '+' : ''}${turns} turn` : '';
      const text = `target <b>${m.target.toFixed(1)}°</b> · measured ${p.toFixed(1)}°`;
      if (m.dread.innerHTML !== text) m.dread.innerHTML = text;
      m.dial.setAttribute('aria-valuenow', m.target.toFixed(1));
    },
    // the commanded-vs-measured strip: position lane (target dashed, the board's trajectory, measured) and the torque lane (the
    // board's torque against the command's max torque and the current limit). Only commanded quantities, never the full state.
    drawPlot(m) {
      const canvas = m.plot;
      const css = (name) => getComputedStyle(m.root).getPropertyValue(name).trim() || '#888';
      const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
      if (!w || !h) return;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
      const g = canvas.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
      const now = m.latest ? m.latest.t : 0, t0 = now - PLOT_S;
      const pts = m.samples.filter((s) => s.t >= t0).map((s) => ({ t: s.t, mode: s.mode, tq: s.tq, maxtq: s.maxtq, pos: deg(s.pos),
        ctrl: s.cpos === null ? NaN : deg(s.cpos), target: s.mode === 10 && s.target !== null && s.target !== undefined ? deg(s.target) : NaN }));
      const left = 46, right = 8, top = 6, gap = 8, bottom = 14;
      const laneH = Math.round((h - top - gap - bottom) * 0.38), mainH = h - top - gap - bottom - laneH;
      let lo = Infinity, hi = -Infinity;
      for (const s of pts) for (const v of [s.pos, s.target, s.ctrl]) if (Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
      if (!Number.isFinite(lo)) { lo = -10; hi = 10; }
      const span = Math.max(10, hi - lo); lo -= span * 0.12; hi += span * 0.12;
      const X = (t) => left + (t - t0) / PLOT_S * (w - left - right), Y = (v) => top + (hi - v) / (hi - lo) * mainH;
      const fg = css('--io-muted'), rule = css('--io-border-soft');
      g.font = `10.5px ${css('--io-font-mono')}`; g.fillStyle = fg; g.strokeStyle = rule; g.lineWidth = 1;
      for (let i = 0; i <= 3; i++) { const v = lo + (hi - lo) * i / 3, y = Y(v); g.beginPath(); g.moveTo(left, y); g.lineTo(w - right, y); g.stroke(); const label = Math.abs(hi - lo) < 30 ? v.toFixed(1) : v.toFixed(0); g.fillText(`${/^-0(\.0)?$/.test(label) ? label.slice(1) : label}°`, 2, y + 3); }
      g.fillText(`−${PLOT_S} s`, left, h - 2); g.fillText('now', w - right - 22, h - 2);
      for (let i = 0; i < pts.length; i++) { // one band per run of Timeout / Fault
        const md = pts[i].mode; if (md !== 11 && md !== 1) continue;
        let j = i; while (j + 1 < pts.length && pts[j + 1].mode === md) j++;
        g.fillStyle = css(md === 1 ? '--io-error-soft' : '--io-warn-soft');
        g.fillRect(X(pts[i].t), top, Math.max(1, X(pts[j].t) - X(pts[i].t)), h - top - bottom);
        i = j;
      }
      const line = (key, color, dash, width, Yf) => {
        g.strokeStyle = color; g.setLineDash(dash); g.lineWidth = width; g.beginPath(); let pen = false;
        for (const s of pts) { const v = s[key]; if (!Number.isFinite(v)) { pen = false; continue; } const x = X(s.t), y = Yf(v); if (pen) g.lineTo(x, y); else g.moveTo(x, y); pen = true; }
        g.stroke(); g.setLineDash([]);
      };
      line('target', css('--cmd-target'), [5, 4], 1.4, Y);
      line('ctrl', css('--cmd-ctrl'), [], 1, Y);
      line('pos', css('--cmd-pos'), [], 2, Y);
      const ly = top + mainH + gap, tq = 3;
      const TY = (v) => ly + (tq - lim(v, -tq, tq)) / (2 * tq) * laneH;
      g.strokeStyle = rule; g.strokeRect(left, ly, w - left - right, laneH);
      g.fillStyle = fg; g.fillText(`+${tq.toFixed(0)}`, 2, ly + 9); g.fillText('N·m', 2, ly + laneH / 2 + 3); g.fillText(`−${tq.toFixed(0)}`, 2, ly + laneH);
      const cap = m.info.max_output_torque_nm;
      if (cap && cap < tq) { g.strokeStyle = css('--cmd-cap'); g.setLineDash([1, 3]); for (const v of [cap, -cap]) { g.beginPath(); g.moveTo(left, TY(v)); g.lineTo(w - right, TY(v)); g.stroke(); } g.setLineDash([]); }
      for (const s of pts) s.nmaxtq = Number.isFinite(s.maxtq) ? -s.maxtq : NaN;
      line('maxtq', css('--cmd-lim'), [4, 3], 1, TY);
      line('nmaxtq', css('--cmd-lim'), [4, 3], 1, TY);
      line('tq', css('--cmd-tq'), [], 1.4, TY);
    },
    playStep(m) {
      const p = m.playing;
      if (!p || !m.latest) return;
      if (m.latest.mode !== 10 && m.latest.mode !== 11) { m.playing = null; servo.renderWps(m); return; }
      const want = m.saved[p.i];
      const at = Math.abs(deg(m.latest.pos) - want) < 0.5 && Math.abs(deg(m.latest.vel)) < 2;
      if (at && p.since === null) p.since = m.latest.t;
      if (p.since !== null && m.latest.t - p.since > 0.3) {
        p.i += 1; p.since = null;
        if (p.i >= m.saved.length) { m.con.print(`played ${m.saved.length} saved positions`, 'info'); m.playing = null; } else { servo.goTo(m, m.saved[p.i], `play #${p.i + 1}`); m.playing = p; }
        servo.renderWps(m);
      }
    },
  };
  Panels.servo = servo;

  // ============================================================================================ the CSS ====
  const CSS = `
.cmd { --cmd-pos: var(--io-info); --cmd-ctrl: var(--io-unknown); --cmd-target: var(--io-text-strong); --cmd-tq: #0d9488; --cmd-lim: var(--io-text); --cmd-cap: var(--io-muted); --cmd-stop: #c8302a;
  --cmd-active: var(--io-info); border: 1px solid var(--io-border); border-radius: var(--io-radius); overflow: hidden; background: var(--io-surface); }
[data-mode="dark"] .cmd { --cmd-tq: #2dd4bf; --cmd-stop: #d7443c; }
.cmd h4 { margin: 14px 0 6px; font: 600 11.5px var(--io-font-ui); text-transform: uppercase; letter-spacing: .04em; color: var(--io-muted); }
.cmd h4 .cmd-plain { text-transform: none; letter-spacing: 0; font-weight: 400; margin-left: 6px; }
.cmd-p1 > div > h4:first-child { margin-top: 0; }
.cmd-muted { color: var(--io-muted); } .cmd-small { font-size: 12px; } .cmd-grow { flex: 1; }
.cmd code { font-family: var(--io-font-mono); font-size: 12px; }
.cmd-strip { display: flex; align-items: center; gap: 14px; padding: 8px 12px; border-bottom: 1px solid var(--io-border); background: var(--io-surface-2, var(--io-surface)); flex-wrap: wrap; }
.cmd-mode { font-weight: 600; padding: 2px 10px; border-radius: var(--io-radius-pill); border: 1px solid var(--io-border); background: var(--io-surface); white-space: nowrap; }
.cmd-mode[data-kind="active"] { border-color: var(--cmd-active); color: var(--cmd-active); }
.cmd-mode[data-kind="bad"] { border-color: var(--io-error); color: var(--io-error-text); }
.cmd-mode[data-kind="warn"] { border-color: var(--io-warn); color: var(--io-warn-text); }
.cmd-read { display: flex; flex-direction: column; line-height: 1.15; min-width: 64px; }
.cmd-read .l { font-size: 10.5px; color: var(--io-muted); text-transform: uppercase; letter-spacing: .04em; }
.cmd-read .v { font-family: var(--io-font-mono); font-size: 13px; font-variant-numeric: tabular-nums; }
.cmd-fault { font-size: 12.5px; color: var(--io-muted); max-width: 260px; }
.cmd-fault.bad { color: var(--io-error-text); font-weight: 600; } .cmd-fault.warn { color: var(--io-warn-text); }
.cmd-wd { width: 70px; height: 6px; border-radius: 3px; background: var(--io-border); overflow: hidden; margin-top: 4px; }
.cmd-wd i { display: block; height: 100%; background: var(--io-ok); width: 0; }
.cmd-wd i[data-kind="none"] { background: var(--io-muted); }
.cmd-pill { border: 1px solid var(--io-border); border-radius: var(--io-radius-pill); padding: 1px 8px; font-size: 11.5px; color: var(--io-muted); background: var(--io-control); white-space: nowrap; }
.cmd-clear { border: 1px solid var(--io-warn); color: var(--io-warn-text); background: var(--io-surface); border-radius: var(--io-radius-sm); padding: 4px 10px; cursor: pointer; font-size: 12.5px; }
.cmd-clear[hidden] { display: none; }
.cmd-stop { background: var(--cmd-stop); color: #fff; border: 0; border-radius: var(--io-radius-sm); padding: 7px 16px; font-weight: 700; letter-spacing: .03em; cursor: pointer; white-space: nowrap; }
.cmd-stop:hover { filter: brightness(1.08); } .cmd-stop small { font-weight: 400; opacity: .85; margin-left: 4px; }
.cmd-stop:focus-visible, .cmd-btn:focus-visible, .cmd-seg button:focus-visible { outline: var(--io-focus-width) solid var(--io-focus); outline-offset: 2px; }
.cmd-cvm { padding: 6px 12px 8px; border-bottom: 1px solid var(--io-border); }
.cmd-cvm-head { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; font-size: 12px; color: var(--io-muted); margin-bottom: 4px; }
.cmd-cvm-head b { font: 600 11.5px var(--io-font-ui); text-transform: uppercase; letter-spacing: .04em; color: var(--io-muted); }
.cmd-plot { display: block; width: 100%; height: clamp(120px, 18vh, 170px); }
.cmd-legend { display: inline-flex; gap: 12px; flex-wrap: wrap; font-size: 11.5px; color: var(--io-muted); margin-left: auto; }
.cmd-legend i { display: inline-block; width: 14px; height: 3px; vertical-align: middle; margin-right: 4px; border-radius: 2px; }
.cmd-legend .c-target { background: repeating-linear-gradient(90deg, var(--cmd-target) 0 4px, transparent 4px 7px); }
.cmd-legend .c-ctrl { background: var(--cmd-ctrl); } .cmd-legend .c-pos { background: var(--cmd-pos); } .cmd-legend .c-tq { background: var(--cmd-tq); }
.cmd-legend .c-lim { background: repeating-linear-gradient(90deg, var(--cmd-lim) 0 4px, transparent 4px 7px); height: 1px; }
.cmd-legend .c-cap { background: repeating-linear-gradient(90deg, var(--cmd-cap) 0 1px, transparent 1px 4px); height: 1px; }
.cmd-legend .c-band { background: var(--io-warn-soft); height: 9px; }
.cmd-split { display: flex; height: 520px; min-height: 0; }
.cmd-gui { flex: none; width: var(--cmd-gui-w, 58%); min-width: 300px; overflow: auto; padding: 12px 14px; }
.cmd-sash { flex: none; width: 8px; margin: 0 -4px; position: relative; z-index: 3; cursor: col-resize; touch-action: none; outline: none; }
.cmd-sash::before { content: ""; position: absolute; top: 0; bottom: 0; left: 3px; width: 1px; background: var(--io-border); }
.cmd-sash:hover::before, .cmd-sash:focus-visible::before, .cmd.resizing .cmd-sash::before { left: 2px; width: 3px; background: var(--io-focus); }
.cmd.resizing { cursor: col-resize; user-select: none; }
.cmd-term { flex: 1 1 auto; min-width: 260px; display: flex; flex-direction: column; min-height: 0; }
@media (max-width: 820px) {
  .cmd-split { flex-direction: column; height: auto; }
  .cmd-gui { width: auto !important; min-width: 0; }
  .cmd-sash { display: none; }
  .cmd-term { height: 420px; border-top: 1px solid var(--io-border); }
}
.cmd-seg { display: inline-flex; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); overflow: hidden; background: var(--io-control); }
.cmd-seg button { border: 0; background: transparent; padding: 5px 12px; cursor: pointer; font-size: 13px; color: var(--io-muted); font-family: inherit; }
.cmd-seg button + button { border-left: 1px solid var(--io-border); }
.cmd-seg button[aria-pressed="true"] { background: var(--io-surface); color: var(--io-text-strong); font-weight: 600; box-shadow: inset 0 -2px 0 var(--io-text-strong); }
.cmd-ctl { display: grid; grid-template-columns: minmax(84px, 120px) minmax(80px, 1fr) 84px; align-items: center; gap: 8px; margin: 6px 0; font-size: 13px; }
.cmd-ctl label { color: var(--io-muted); }
.cmd-ctl input[type=range] { width: 100%; accent-color: var(--io-text-strong); }
.cmd-ctl output { font-family: var(--io-font-mono); font-size: 12.5px; text-align: right; font-variant-numeric: tabular-nums; }
.cmd-ctl .key { grid-column: 2 / 4; font-family: var(--io-font-mono); font-size: 11px; color: var(--io-muted); margin-top: -6px; }
.cmd-row { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; align-items: center; }
.cmd-jog, .cmd-gen { margin-top: 0; }
.cmd-field { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; color: var(--io-muted); }
.cmd-field input { width: 62px; font: 12.5px var(--io-font-mono); padding: 4px 6px; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); background: var(--io-field); color: var(--io-text-strong); }
.cmd-btn { border: 1px solid var(--io-border); background: var(--io-surface); color: var(--io-text); border-radius: var(--io-radius-sm); padding: 5px 12px; cursor: pointer; font: 13px var(--io-font-ui); }
.cmd-btn:hover { background: var(--io-control-hover); }
.cmd-btn.cmd-primary { background: var(--io-text-strong); color: var(--io-surface); border-color: var(--io-text-strong); }
.cmd-btn.cmd-tune { border-style: dashed; color: var(--io-muted); }
.cmd-p1 { display: grid; grid-template-columns: 250px 1fr; gap: 16px; align-items: start; }
@media (max-width: 1100px) { .cmd-p1 { grid-template-columns: 1fr; } }
.cmd-dialcol { display: flex; flex-direction: column; align-items: center; }
.cmd-dial { width: 220px; height: 220px; touch-action: none; user-select: none; cursor: grab; outline: none; }
.cmd-dial:focus-visible { outline: var(--io-focus-width) solid var(--io-focus); outline-offset: 2px; border-radius: 50%; }
.cmd-dial.drag { cursor: grabbing; }
.cmd-dial .d-face { fill: var(--io-control); stroke: var(--io-border); }
.cmd-dial .d-tick { stroke: var(--io-muted); stroke-width: .8; } .cmd-dial .d-tick.big { stroke-width: 1.6; }
.cmd-dial .d-label { font-size: 11px; fill: var(--io-muted); font-family: var(--io-font-ui); }
.cmd-dial .d-ctrl { stroke: var(--cmd-ctrl); stroke-width: 2; stroke-dasharray: 3 3; }
.cmd-dial .d-needle { stroke: var(--cmd-pos); stroke-width: 4; stroke-linecap: round; }
.cmd-dial .d-hub { fill: var(--cmd-pos); }
.cmd-dial .d-knob { fill: var(--io-text-strong); stroke: var(--io-surface); stroke-width: 2.5; }
.cmd-dial-read { font-family: var(--io-font-mono); font-size: 12.5px; text-align: center; margin-top: 4px; }
.cmd-live { display: flex; align-items: center; gap: 8px; margin: 8px 0; font-size: 13px; align-self: stretch; }
.cmd-switch { width: 34px; height: 20px; border-radius: 10px; background: var(--io-border); position: relative; border: 0; cursor: pointer; padding: 0; flex: none; }
.cmd-switch::after { content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: var(--io-surface); transition: left .12s; }
.cmd-switch[aria-checked="true"] { background: var(--io-ok); }
.cmd-switch[aria-checked="true"]::after { left: 16px; }
.cmd-wps { list-style: none; margin: 0; padding: 0; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); max-height: 170px; overflow: auto; }
.cmd-wps li { display: flex; align-items: center; gap: 8px; padding: 5px 8px; border-bottom: 1px solid var(--io-border-soft); font-size: 12.5px; }
.cmd-wps li:last-child { border-bottom: 0; } .cmd-wps li.now { background: var(--io-hover); }
.cmd-wps .ang { width: 64px; font-family: var(--io-font-mono); text-align: right; }
.cmd-wps code { flex: 1; color: var(--io-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cmd-wps .empty { color: var(--io-muted); }
.cmd-x { border: 0; background: transparent; cursor: pointer; color: var(--io-muted); }
`;
  function injectCss() {
    if (typeof document === 'undefined' || document.querySelector('style[data-layout="command"]')) return;
    const style = document.createElement('style');
    style.dataset.layout = 'command';
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  root.IOCommandTab = { mount, unmount, mounted: () => (M ? { path: M.path, token: M.token } : null), internals: { Memory, Panels } };
})(typeof window !== 'undefined' ? window : globalThis);
