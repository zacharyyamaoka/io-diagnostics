// The cameras' Command panels (docs/command-v1.md), registered in window.IOCommandPanels beside moteus' "servo" (detail/command.js):
//
// - "gimbal" (OBSBOT): proposal A "Aim the picture" of reports/command-page-obsbot-2026-12-10.html with proposal C's saved views. The
//   live picture is the main surface: click a spot = center-on, scroll = zoom, the pad = look; every action prints the obsbot-agent
//   line it sent (tagged GUI). The strip shows where the gimbal IS beside what it was TOLD (after the camera's clamp), and a plot of
//   both over the last 10 s: the camera's "commanded vs actual".
// - "probe" (RealSense): proposal B "Probe the frame" of reports/command-page-realsense-2026-12-10.html with A's Start / Freeze /
//   Hardware reset toolbar. One big frame (depth, colour or both): click = f.point(u, v), drag = f.roi(...); the knobs that change
//   the depth (laser, projector, preset, IR auto exposure) are cam.conf_set lines. The strip shows what the device used for the frame
//   on screen (exposure, gain, laser, fill): the camera's "commanded vs actual" is a knob's asked value against the value it kept.
//
// The frame (session, poll as heartbeat, the split, STOP / Esc) is command.js'; the pictures come from GET /api/v1/command/frame when
// the poll says a newer one exists (panel.frames).
'use strict';
(function (root) {
  const Panels = root.IOCommandPanels = root.IOCommandPanels || {};
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const read = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch (_) { return fallback; } };
  const write = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* this page only */ } };
  const lim = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const num = (x, d = 1) => (x === null || x === undefined || !Number.isFinite(+x) ? '—' : String(+Number(x).toFixed(d)));
  const PLOT_S = 10;

  // fetch the newest picture of `name` into an <img>, one request in flight per picture
  function pull(m, img, name, seq, state) {
    if (!img || !m.token || !seq || seq <= (state.seq || 0) || state.loading) return;
    state.loading = true;
    const done = () => { state.loading = false; };
    img.onload = () => { state.seq = seq; done(); };
    img.onerror = done;
    img.src = m.api.frameUrl(name, seq);
  }

  // ======================================================================================================= the OBSBOT =========
  const PICTURE = [1920, 1080];
  const VIEWS_KEY = 'io-diagnostics.command.views.'; // + entity path: a saved view is just its goto line (proposal C)
  // WHY data-g-* / data-p-* names throughout: app.js reads a clicked [data-go] or [data-view] as page navigation
  const gimbal = {
    stopLine: 'stop',
    lostNote: 'The camera was told nothing more.',
    greeting(m, answer) {
      // WHY say the route: a camera behind another computer's door (plugins.d/obsbot_door.toml) is real, but not on this computer's USB
      const via = answer.info && answer.info.via;
      return `${answer.board}: console open on the ${m.backend === 'real' ? (via ? `REAL camera on ${via}` : 'REAL camera') : "firmware twin (driver_obsbot's Tiny 4K: its control table and slewing gimbal; nothing opens)"}. `
        + 'Click the picture to centre a spot, scroll to zoom. Every GUI action prints the obsbot-agent line it sent, tagged GUI.';
    },
    html(m) {
      const real = m.backend === 'real';
      return `<div class="cmd-strip">
    <span class="cmd-mode" data-cmd-mode>Connecting…</span>
    <div class="cmd-read"><span class="l">Pan now · told</span><span class="v" data-g-r="pan">—</span></div>
    <div class="cmd-read"><span class="l">Tilt now · told</span><span class="v" data-g-r="tilt">—</span></div>
    <div class="cmd-read"><span class="l">Zoom now · told</span><span class="v" data-g-r="zoom">—</span></div>
    <div class="cmd-read"><span class="l">Moves</span><span class="v" data-g-r="moves">—</span></div>
    <div class="cmd-read"><span class="l">Field of view</span><span class="v" data-g-r="fov">—</span></div>
    <span class="cmd-grow"></span>
    <span class="cmd-pill" data-g-pill title="${esc(real ? 'Commands go to the camera on this computer' : "driver_obsbot's firmware twin; nothing opens")}">${real ? 'real camera' : 'firmware twin'}</span>
    <button class="cmd-stop" data-cmd-stop title="Holds the gimbal where it is and ends a scan. Esc works anywhere on this tab.">STOP <small>Esc</small></button>
  </div>
  <div class="cmd-cvm" title="Where the gimbal is (solid) against what it was told (dashed), after the camera's clamp and step">
    <div class="cmd-cvm-head"><b>Told vs now</b> · last ${PLOT_S} s
      <span class="cmd-legend"><span><i class="c-target"></i>told</span><span><i class="c-pos"></i>pan now</span><span><i class="c-tq"></i>tilt now</span></span></div>
    <canvas class="cmd-plot cam-plot" data-g-plot></canvas>
  </div>`;
    },
    gui() {
      return `<div class="cam-a">
      <div class="cam-frame" data-g-frame tabindex="0" title="Click: centre that spot (center-on) · scroll: zoom">
        <img data-g-img alt="The OBSBOT's live picture">
        <svg class="cam-cross" viewBox="0 0 100 100" preserveAspectRatio="none"><path d="M50 44V56M44 50H56"/></svg>
        <div class="cam-off" data-g-off>waiting for the picture…</div>
        <div class="cam-cap" data-g-cap></div>
      </div>
      <div class="cam-side">
        <h4>Look</h4>
        <div class="cam-pad">
          <span></span><button class="cmd-btn" data-look="up" aria-label="look up">▲</button><span></span>
          <button class="cmd-btn" data-look="left" aria-label="look left">◀</button><button class="cmd-btn" data-g-center title="center: pan 0, tilt 0, widest" aria-label="center">⌂</button><button class="cmd-btn" data-look="right" aria-label="look right">▶</button>
          <span></span><button class="cmd-btn" data-look="down" aria-label="look down">▼</button><span></span>
        </div>
        <div class="cmd-row"><span class="cmd-small cmd-muted">step</span><div class="cmd-seg" data-g-steps>${[5, 20, 45].map((v) => `<button data-v="${v}" aria-pressed="${v === 20}">${v}°</button>`).join('')}</div></div>
        <h4>Zoom</h4>
        <div class="cmd-ctl cam-zoom"><label for="g-zoom">0 to 100</label><input type="range" id="g-zoom" data-g-zoom min="0" max="100" step="1"><output data-g-zoomv>0</output></div>
        <div class="cmd-row"><button class="cmd-btn" data-zoom="out">Zoom out</button><button class="cmd-btn" data-zoom="in">Zoom in</button></div>
        <div class="cmd-row"><button class="cmd-btn" data-g-snap>Snapshot</button><button class="cmd-btn" data-g-scan title="scan: a pan sweep, a picture per step, then home">Scan the room</button></div>
        <h4>Saved views <span class="cmd-muted cmd-small cmd-plain">each is its goto line</span></h4>
        <ul class="cmd-wps" data-g-views></ul>
        <div class="cmd-row"><input class="cam-name" data-g-vname maxlength="24" placeholder="name this view" aria-label="View name"><button class="cmd-btn" data-g-save>Save this view</button></div>
        <h4>Last snapshot</h4>
        <div class="cam-snap"><img data-g-snapimg alt="The last snapshot"><span class="cmd-muted cmd-small" data-g-snapcap>none yet: Snapshot or Scan</span></div>
      </div>
    </div>`;
    },
    context(m) { return { ranges: (m.info && m.info.ranges) || {} }; },
    status(m, text) { if (m.modeEl) { m.modeEl.textContent = text; m.modeEl.dataset.kind = ''; } },
    dropStream() {},
    typed() { return true; },
    reply(m, answer) { return answer.reply || [`ERR ${answer.message || 'no answer'}`]; },
    opened(m) {
      gimbal.renderViews(m);
      const via = m.info && m.info.via, pill = via && m.root.querySelector('[data-g-pill]');
      if (pill) { pill.textContent = 'real camera · LAN door'; pill.title = `Commands go to the camera on ${via}`; }
    },
    sample(m, s) {
      m.latest = s;
      m.samples.push(s);
      while (m.samples.length && m.samples[0].t < s.t - PLOT_S - 1) m.samples.shift();
    },
    frames(m, frames) {
      if (frames.image) pull(m, m.img, 'image', frames.image.seq, m.imgState);
      if (frames.snapshot && frames.snapshot.seq > (m.snapState.seq || 0)) {
        pull(m, m.snapImg, 'snapshot', frames.snapshot.seq, m.snapState);
        m.snapCap.textContent = `pan ${num(frames.snapshot.pan_deg)}°, tilt ${num(frames.snapshot.tilt_deg)}°, zoom ${frames.snapshot.zoom} · ${frames.snapshot.source_width}×${frames.snapshot.source_height}`;
      }
    },
    send(m, line, why) { m.api.send(line, { source: 'gui', why }); },
    views(m) { return read(VIEWS_KEY + m.path, [{ name: 'Home', pan: 0, tilt: 0, zoom: 0 }]); },
    renderViews(m) {
      const views = gimbal.views(m);
      m.viewsEl.innerHTML = views.map((v, i) => `<li><button class="cmd-btn" data-g-go="${i}">${esc(v.name)}</button><code>goto --pan ${v.pan} --tilt ${v.tilt} --zoom ${v.zoom}</code><button class="cmd-x" data-g-x="${i}" aria-label="forget ${esc(v.name)}" title="forget this view">×</button></li>`).join('')
        || '<li class="empty">none yet</li>';
    },
    wire(m) {
      const q = (sel) => m.root.querySelector(sel);
      m.modeEl = q('[data-cmd-mode]'); m.img = q('[data-g-img]'); m.snapImg = q('[data-g-snapimg]'); m.snapCap = q('[data-g-snapcap]');
      m.viewsEl = q('[data-g-views]'); m.plot = q('[data-g-plot]'); m.frameEl = q('[data-g-frame]'); m.zoomEl = q('[data-g-zoom]'); m.zoomV = q('[data-g-zoomv]');
      m.imgState = {}; m.snapState = {};
      m.step = 20;
      m.img.addEventListener('load', () => { q('[data-g-off]').hidden = true; });
      m.frameEl.addEventListener('click', (e) => {
        if (!m.token) return;
        const r = m.img.getBoundingClientRect();
        if (!r.width) return;
        const x = Math.round(lim((e.clientX - r.left) / r.width, 0, 0.9995) * PICTURE[0]), y = Math.round(lim((e.clientY - r.top) / r.height, 0, 0.9995) * PICTURE[1]);
        gimbal.send(m, `center-on --x ${x} --y ${y}`, 'clicked the picture');
      });
      m.frameEl.addEventListener('wheel', (e) => {
        e.preventDefault();
        const base = m.wheelZoom ?? (m.latest ? m.latest.czoom : 0);
        m.wheelZoom = lim(base + (e.deltaY < 0 ? 5 : -5), 0, 100);
        m.zoomEl.value = m.wheelZoom; m.zoomV.textContent = m.wheelZoom;
        clearTimeout(m.wheelTimer);
        m.wheelTimer = setTimeout(() => { gimbal.send(m, `zoom ${m.wheelZoom}`, 'scrolled'); m.wheelZoom = null; }, 250);
      }, { passive: false });
      m.root.addEventListener('click', (e) => {
        const t = e.target.closest('button');
        if (!t || !m.root.contains(t)) return;
        if (t.matches('[data-cmd-stop]')) { m.api.stop('STOP'); return; }
        if (t.dataset.look) { gimbal.send(m, `look ${t.dataset.look}${m.step === 20 ? '' : ` --degrees ${m.step}`}`); return; }
        if (t.matches('[data-g-center]')) { gimbal.send(m, 'center'); return; }
        if (t.dataset.zoom) { gimbal.send(m, `zoom ${t.dataset.zoom}`); return; }
        if (t.matches('[data-g-snap]')) { gimbal.send(m, 'snapshot'); return; }
        if (t.matches('[data-g-scan]')) { gimbal.send(m, 'scan'); return; }
        if (t.closest('[data-g-steps]')) {
          m.step = Number(t.dataset.v);
          t.parentElement.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b === t)));
          return;
        }
        if (t.dataset.gGo !== undefined) { const v = gimbal.views(m)[Number(t.dataset.gGo)]; if (v) gimbal.send(m, `goto --pan ${v.pan} --tilt ${v.tilt} --zoom ${v.zoom}`, `saved view ${v.name}`); return; }
        if (t.dataset.gX !== undefined) { const views = gimbal.views(m); views.splice(Number(t.dataset.gX), 1); write(VIEWS_KEY + m.path, views); gimbal.renderViews(m); return; }
        if (t.matches('[data-g-save]')) {
          const s = m.latest; if (!s) return;
          const input = q('[data-g-vname]'), views = gimbal.views(m);
          views.push({ name: (input.value.trim() || `View ${views.length + 1}`).slice(0, 24), pan: Math.round(s.cpan), tilt: Math.round(s.ctilt), zoom: s.czoom });
          write(VIEWS_KEY + m.path, views); input.value = ''; gimbal.renderViews(m);
        }
      });
      m.zoomEl.addEventListener('input', () => { m.zoomV.textContent = m.zoomEl.value; });
      m.zoomEl.addEventListener('change', () => gimbal.send(m, `zoom ${m.zoomEl.value}`));
    },
    fov(zoom) { // the measured lens (driver_obsbot optics): 78° wide at zoom 0, 23° at 100, magnification between
      const mag = 1 + (78 / 23 - 1) * zoom / 100;
      return { h: 2 * Math.atan(Math.tan(78 / 2 * Math.PI / 180) / mag) * 180 / Math.PI, mag };
    },
    frame(m) {
      const s = m.latest;
      const set = (k, v) => { const el = m.root.querySelector(`[data-g-r="${k}"]`); if (el && el.textContent !== v) el.textContent = v; };
      if (!s) return;
      set('pan', `${num(s.pan)}° · ${num(s.cpan, 0)}°`); set('tilt', `${num(s.tilt)}° · ${num(s.ctilt, 0)}°`); set('zoom', `${num(s.zoom, 0)} · ${s.czoom}`);
      set('moves', String(s.moves)); const f = gimbal.fov(s.zoom || 0); set('fov', `${f.h.toFixed(0)}° · ×${f.mag.toFixed(1)}`);
      const mode = s.scan ? 'Scanning' : s.moving ? 'Moving' : 'Still';
      if (m.token && m.modeEl.textContent !== mode) { m.modeEl.textContent = mode; m.modeEl.dataset.kind = s.moving || s.scan ? 'active' : ''; }
      if (document.activeElement !== m.zoomEl && m.wheelZoom == null) { m.zoomEl.value = s.czoom; m.zoomV.textContent = s.czoom; }
      const cap = m.root.querySelector('[data-g-cap]');
      const text = `pan ${num(s.pan)}° · tilt ${num(s.tilt)}° · zoom ${num(s.zoom, 0)}${s.moving ? ' · moving' : ''}`;
      if (cap.textContent !== text) cap.textContent = text;
      gimbal.drawPlot(m);
    },
    drawPlot(m) {
      const c = m.plot, dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
      if (!w || !h) return;
      if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
      const x = c.getContext('2d'); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, w, h);
      const css = getComputedStyle(m.root), col = (v, f) => css.getPropertyValue(v).trim() || f;
      const S = m.samples; if (!S.length) return;
      const t1 = S[S.length - 1].t, t0 = t1 - PLOT_S;
      let lo = -10, hi = 10;
      for (const s of S) for (const v of [s.pan, s.cpan, s.tilt, s.ctilt]) if (Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
      const pad = (hi - lo) * 0.1; lo -= pad; hi += pad;
      const X = (t) => 40 + (t - t0) / PLOT_S * (w - 48), Y = (v) => 6 + (hi - v) / (hi - lo) * (h - 18);
      x.strokeStyle = col('--io-border', '#ccc'); x.lineWidth = 1; x.font = '10.5px system-ui'; x.fillStyle = col('--io-muted', '#888');
      const labelled = [];
      for (const v of [0, lo + pad, hi - pad]) {
        if (labelled.some((y) => Math.abs(y - Y(v)) < 12)) continue; // WHY: two labels closer than a line of text read as one ("0° -10°")
        labelled.push(Y(v)); x.beginPath(); x.moveTo(40, Y(v)); x.lineTo(w - 8, Y(v)); x.stroke(); x.fillText(`${v.toFixed(0)}°`, 4, Y(v) + 3);
      }
      const line = (key, color, dash) => {
        x.strokeStyle = color; x.lineWidth = dash ? 1.5 : 2; x.setLineDash(dash ? [5, 4] : []); x.beginPath(); let on = false;
        for (const s of S) { if (s.t < t0 || !Number.isFinite(s[key])) { on = false; continue; } if (on) x.lineTo(X(s.t), Y(s[key])); else { x.moveTo(X(s.t), Y(s[key])); on = true; } }
        x.stroke(); x.setLineDash([]);
      };
      line('cpan', col('--cmd-target', '#888'), true); line('ctilt', col('--cmd-target', '#888'), true);
      line('pan', col('--cmd-pos', '#2563eb'), false); line('tilt', col('--cmd-tq', '#0d9488'), false);
    },
  };
  Panels.gimbal = gimbal;

  // ===================================================================================================== the RealSense ========
  const PRESETS = ['Custom', 'Default', 'Hand', 'High Accuracy', 'High Density', 'Medium Density'];
  const probe = {
    stopLine: 'cam.stop()',
    lostNote: 'The console stops the stream on its own when the page goes quiet.',
    greeting(m, answer) {
      // WHY the serial: with two RealSense cameras on one host it is what says this tab commands THIS one (plugins serial_from)
      const serial = answer.info && answer.info.serial ? `, RealSense serial ${answer.info.serial}` : '';
      return `${answer.board}: console open on the ${m.backend === 'real' ? 'REAL camera' : `firmware twin (driver_realsense's ${(m.info && m.info.model) || 'D4xx'}: its option table and ISP loops over a packaged scene; nothing opens)`}${serial}. `
        + 'Press Start (cam.start()), then click the frame for a 3D point or drag a box. Every GUI action prints the driver call it made, tagged GUI.';
    },
    html(m) {
      const real = m.backend === 'real';
      return `<div class="cmd-strip">
    <span class="cmd-mode" data-cmd-mode>Connecting…</span>
    <div class="cmd-read"><span class="l">Frame</span><span class="v" data-p-r="frame">—</span></div>
    <div class="cmd-read"><span class="l">Rate</span><span class="v" data-p-r="fps">—</span></div>
    <div class="cmd-read" title="what the device used for the frame on screen (auto exposure picks it)"><span class="l">Exposure used</span><span class="v" data-p-r="exposure">—</span></div>
    <div class="cmd-read"><span class="l">Gain used</span><span class="v" data-p-r="gain">—</span></div>
    <div class="cmd-read"><span class="l">Laser</span><span class="v" data-p-r="laser">—</span></div>
    <div class="cmd-read" title="pixels with a depth"><span class="l">Depth fill</span><span class="v" data-p-r="fill">—</span></div>
    <span class="cmd-grow"></span>
    <span class="cmd-pill" title="${esc(real ? 'Commands go to the camera on this computer' : "driver_realsense's firmware twin; nothing opens")}">${real ? 'real camera' : 'firmware twin'}</span>
    <button class="cmd-stop" data-cmd-stop title="Stops the stream (cam.stop()). Esc works anywhere on this tab.">STOP <small>Esc</small></button>
  </div>`;
    },
    gui() {
      return `<div class="cam-b">
      <div class="cmd-row cam-tools">
        <button class="cmd-btn cmd-primary" data-p-start>Start</button>
        <button class="cmd-btn" data-p-freeze>Freeze</button>
        <button class="cmd-btn" data-p-reset title="cam.hardware_reset(): power-cycles the camera, options back to defaults">Hardware reset</button>
        <span class="cmd-grow"></span>
        <div class="cmd-seg" data-p-view aria-label="What the frame shows (view only, sends nothing)">${['depth', 'rgb', 'blend'].map((v) => `<button data-v="${v}" aria-pressed="${v === 'depth'}">${v === 'rgb' ? 'RGB' : v[0].toUpperCase() + v.slice(1)}</button>`).join('')}</div>
      </div>
      <div class="cam-frame cam-probe" data-p-big title="Click: f.point(u, v) · drag: f.roi(u0, v0, u1, v1)">
        <img data-p-rgb alt="Colour stream"><img data-p-depth alt="Depth, aligned to colour">
        <canvas data-p-ov width="640" height="480"></canvas>
        <div class="cam-off" data-p-off>stream stopped: press Start or type cam.start()</div>
        <div class="cam-cap" data-p-cap>depth: near warm · far cool · black = no depth</div>
      </div>
      <div class="cam-probe-read">
        <div><h4>Last point</h4><div class="cam-big" data-p-point><span class="cmd-muted">Click the frame.</span></div></div>
        <div><h4>Region</h4><div class="cam-big" data-p-roi><span class="cmd-muted">Drag a box on the frame.</span></div></div>
      </div>
      <h4>Pinned points <span class="cmd-muted cmd-small cmd-plain">last 6 · mm, camera frame</span></h4>
      <table class="cam-pins"><thead><tr><th>#</th><th>u, v px</th><th>Z mm</th><th>X, Y mm</th><th>ray °</th></tr></thead><tbody data-p-pins></tbody></table>
      <h4>Knobs that change the depth <span class="cmd-muted cmd-small cmd-plain">each is a cam.conf_set line; the strip shows what the device kept</span></h4>
      <div data-p-knobs></div>
    </div>`;
    },
    context(m) { return { options: (m.info && m.info.options) || {} }; },
    status(m, text) { if (m.modeEl) { m.modeEl.textContent = text; m.modeEl.dataset.kind = ''; } },
    dropStream() {},
    typed() { return true; },
    // the console's machine lines ({"point": ...} / {"roi": ...}) draw the pin or the box; the person reads the Python line
    reply(m, answer) {
      const shown = [];
      for (const r of answer.reply || [`ERR ${answer.message || 'no answer'}`]) {
        if (r.startsWith('{')) { try { probe.machine(m, JSON.parse(r)); continue; } catch (_) { /* a reply that only looks like JSON */ } }
        shown.push(r);
      }
      if (answer.line && /^cam\.conf_set/.test(answer.line) && answer.ok) probe.kept(m, answer.line, shown[0]);
      if (answer.line === 'f = cam.capture()' && answer.ok) { m.frozen = true; probe.syncButtons(m); }
      if (answer.line === 'f = None') { m.frozen = false; probe.syncButtons(m); }
      if (answer.line === 'cam.hardware_reset()' && answer.ok) { m.values = {}; probe.loadValues(m); }
      return shown;
    },
    machine(m, obj) {
      if (obj.point) {
        const p = obj.point; m.pinK = (m.pinK || 0) + 1;
        m.pins = [{ ...p, k: m.pinK }, ...(m.pins || [])].slice(0, 6); m.roiBox = m.roiBox || null;
        m.pointEl.innerHTML = p.z ? `<b>${p.z.toFixed(0)} mm</b><span>x ${p.x.toFixed(1)} · y ${p.y.toFixed(1)} mm · pixel (${p.u}, ${p.v}) · ray ${p.ray[0].toFixed(1)}°, ${p.ray[1].toFixed(1)}°</span>`
          : `<b class="hole">no depth</b><span>pixel (${p.u}, ${p.v}): a hole. Shadow beside an edge, no texture (raise the laser), or IR saturated (lower it).</span>`;
        m.pinsEl.innerHTML = m.pins.map((q) => `<tr><td>${q.k}</td><td>${q.u}, ${q.v}</td><td>${q.z ? q.z.toFixed(0) : '—'}</td><td>${q.z ? `${q.x.toFixed(0)}, ${q.y.toFixed(0)}` : '—'}</td><td>${q.ray[0].toFixed(1)}, ${q.ray[1].toFixed(1)}</td></tr>`).join('');
      }
      if (obj.roi) {
        const r = obj.roi; m.roiBox = r.box;
        m.roiEl.innerHTML = r.n ? `<b>${r.mean.toFixed(1)} mm</b><span>σ ${r.std.toFixed(2)} mm · fill ${r.fill.toFixed(0)}% · min ${r.min.toFixed(0)} · max ${r.max.toFixed(0)} mm · ${r.n}/${r.total} px</span>`
          : `<b class="hole">no depth</b><span>${r.total} px in the box, none with a depth</span>`;
      }
      probe.drawOverlay(m);
    },
    kept(m, line, value) {
      const found = line.match(/^cam\.conf_set\("([^"]+)", (.+)\)$/);
      if (!found || value === undefined || Number.isNaN(parseFloat(value))) return;
      m.values[found[1]] = parseFloat(value);
      probe.syncKnobs(m);
    },
    // the knobs' current values: quiet conf_get lines (not echoed: reading is not commanding)
    async loadValues(m) {
      for (const key of probe.knobKeys(m)) {
        if (!m.token) return;
        try {
          const answer = await m.con.post('line', { path: m.path, token: m.token, line: `cam.conf_get("${key}")` });
          const v = answer.ok && answer.reply ? parseFloat(answer.reply[0]) : NaN;
          if (Number.isFinite(v)) m.values[key] = v;
        } catch (_) { /* the next open reads again */ }
      }
      probe.syncKnobs(m);
    },
    sensor(m) { return (m.info && m.info.model) === 'D405' ? 'stereo' : 'depth'; },
    knobKeys(m) { const s = probe.sensor(m); return [...(s === 'depth' ? ['depth.laser_power', 'depth.emitter_enabled'] : []), `${s}.visual_preset`, `${s}.enable_auto_exposure`]; },
    buildKnobs(m) {
      const s = probe.sensor(m), options = (m.info && m.info.options) || {}, d405 = s === 'stereo';
      const laser = options['depth.laser_power'] || { min: 0, max: 360, step: 30 };
      m.knobsEl.innerHTML = `
        <div class="cmd-ctl"><label for="p-laser">Laser power</label><input type="range" id="p-laser" data-p-laser min="${laser.min}" max="${laser.max}" step="${laser.step}" ${d405 ? 'disabled' : ''}><output data-p-laserv>—</output>
          <span class="key">${d405 ? 'a D405 has no projector (type it: the driver refuses it)' : `depth.laser_power [${laser.min} … ${laser.max}] step ${laser.step} mW`}</span></div>
        <div class="cmd-ctl"><label>Projector</label><button class="cmd-switch" role="switch" data-p-emitter aria-label="Projector" ${d405 ? 'disabled' : ''}></button><span></span><span class="key">depth.emitter_enabled</span></div>
        <div class="cmd-ctl"><label for="p-preset">Depth preset</label><select id="p-preset" data-p-preset class="cam-select">${PRESETS.map((p, i) => `<option value="${i}">${p}</option>`).join('')}</select><span></span><span class="key">${s}.visual_preset</span></div>
        <div class="cmd-ctl"><label>Auto exposure (IR)</label><button class="cmd-switch" role="switch" data-p-ae aria-label="IR auto exposure"></button><span></span><span class="key">${s}.enable_auto_exposure</span></div>`;
      const set = (opt, v) => m.api.send(`cam.conf_set("${opt}", ${v})`, { source: 'gui' });
      const lp = m.knobsEl.querySelector('[data-p-laser]'), lpv = m.knobsEl.querySelector('[data-p-laserv]');
      lp.addEventListener('input', () => { lpv.textContent = `${lp.value} mW`; });
      lp.addEventListener('change', () => set('depth.laser_power', lp.value));
      m.knobsEl.querySelector('[data-p-emitter]').addEventListener('click', () => set('depth.emitter_enabled', m.values['depth.emitter_enabled'] >= 1 ? 0 : 1));
      m.knobsEl.querySelector('[data-p-preset]').addEventListener('change', (e) => set(`${s}.visual_preset`, e.target.value));
      m.knobsEl.querySelector('[data-p-ae]').addEventListener('click', () => set(`${s}.enable_auto_exposure`, m.values[`${s}.enable_auto_exposure`] >= 1 ? 'False' : 'True'));
    },
    syncKnobs(m) {
      const s = probe.sensor(m), v = m.values, q = (sel) => m.knobsEl.querySelector(sel);
      const lp = q('[data-p-laser]');
      if (lp && Number.isFinite(v['depth.laser_power']) && document.activeElement !== lp) { lp.value = v['depth.laser_power']; q('[data-p-laserv]').textContent = `${v['depth.laser_power']} mW`; }
      const em = q('[data-p-emitter]'); if (em) em.setAttribute('aria-checked', String(v['depth.emitter_enabled'] >= 1));
      const pr = q('[data-p-preset]'); if (pr && Number.isFinite(v[`${s}.visual_preset`])) pr.value = String(v[`${s}.visual_preset`]);
      const ae = q('[data-p-ae]'); if (ae) ae.setAttribute('aria-checked', String(v[`${s}.enable_auto_exposure`] >= 1));
    },
    opened(m) { m.values = m.values || {}; probe.buildKnobs(m); probe.loadValues(m); probe.syncButtons(m); },
    sample(m, s) {
      const was = m.latest && m.latest.streaming;
      m.latest = s;
      if (was !== s.streaming) { probe.syncButtons(m); if (s.streaming) probe.loadValues(m); }
    },
    frames(m, frames) {
      if (frames.rgb) pull(m, m.rgbImg, 'rgb', frames.rgb.seq, m.rgbState);
      if (frames.depth) pull(m, m.depthImg, 'depth', frames.depth.seq, m.depthState);
      const f = frames.rgb || frames.depth;
      if (f && f.width) m.size = [f.width, f.height];
    },
    syncButtons(m) {
      const s = m.latest || {}, q = (sel) => m.root.querySelector(sel);
      q('[data-p-start]').textContent = s.streaming ? 'Stop' : 'Start';
      const fr = q('[data-p-freeze]'); fr.textContent = m.frozen ? 'Frozen: go live' : 'Freeze'; fr.setAttribute('aria-pressed', String(!!m.frozen));
      q('[data-p-off]').hidden = !!s.streaming || !!m.frozen;
    },
    uv(m, e) {
      const r = m.big.getBoundingClientRect(), [W, H] = m.size;
      return [Math.round(lim((e.clientX - r.left) / r.width, 0, 0.999) * W), Math.round(lim((e.clientY - r.top) / r.height, 0, 0.999) * H)];
    },
    setView(m, view) {
      m.view = view;
      m.big.dataset.pShow = view; // WHY not data-view: app.js reads a clicked [data-view] as the page's view switch
      m.root.querySelectorAll('[data-p-view] button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === view)));
    },
    wire(m) {
      const q = (sel) => m.root.querySelector(sel);
      m.modeEl = q('[data-cmd-mode]'); m.big = q('[data-p-big]'); m.rgbImg = q('[data-p-rgb]'); m.depthImg = q('[data-p-depth]'); m.ov = q('[data-p-ov]');
      m.pointEl = q('[data-p-point]'); m.roiEl = q('[data-p-roi]'); m.pinsEl = q('[data-p-pins]'); m.knobsEl = q('[data-p-knobs]');
      m.rgbState = {}; m.depthState = {}; m.size = [640, 480]; m.values = {}; m.pins = [];
      probe.setView(m, read('io-diagnostics.command.rs-view', 'depth'));
      m.root.addEventListener('click', (e) => {
        const t = e.target.closest('button');
        if (!t || !m.root.contains(t)) return;
        if (t.matches('[data-cmd-stop]')) { m.api.stop('STOP'); return; }
        if (t.matches('[data-p-start]')) { m.api.send(m.latest && m.latest.streaming ? 'cam.stop()' : 'cam.start()', { source: 'gui' }); return; }
        if (t.matches('[data-p-freeze]')) { m.api.send(m.frozen ? 'f = None' : 'f = cam.capture()', { source: 'gui' }); return; }
        if (t.matches('[data-p-reset]')) { m.api.send('cam.hardware_reset()', { source: 'gui' }); return; }
        if (t.closest('[data-p-view]')) { probe.setView(m, t.dataset.v); write('io-diagnostics.command.rs-view', t.dataset.v); }
      });
      m.big.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 || !(m.latest && (m.latest.streaming || m.frozen))) return;
        const [u, v] = probe.uv(m, e); m.drag = { u0: u, v0: v, u1: u, v1: v, moved: false };
        try { m.big.setPointerCapture(e.pointerId); } catch (_) { /* a synthetic pointer */ }
      });
      m.big.addEventListener('pointermove', (e) => {
        if (!m.drag) return;
        const [u, v] = probe.uv(m, e); m.drag.u1 = u; m.drag.v1 = v;
        if (Math.abs(u - m.drag.u0) + Math.abs(v - m.drag.v0) > 8) m.drag.moved = true;
        probe.drawOverlay(m);
      });
      m.big.addEventListener('pointerup', () => {
        const d = m.drag; m.drag = null; if (!d) return;
        if (d.moved) m.api.send(`f.roi(${Math.min(d.u0, d.u1)}, ${Math.min(d.v0, d.v1)}, ${Math.max(d.u0, d.u1)}, ${Math.max(d.v0, d.v1)})`, { source: 'gui' });
        else m.api.send(`f.point(${d.u0}, ${d.v0})`, { source: 'gui' });
      });
    },
    drawOverlay(m) {
      const [W, H] = m.size, c = m.ov;
      if (c.width !== W) { c.width = W; c.height = H; }
      const x = c.getContext('2d'); x.clearRect(0, 0, W, H); x.lineWidth = 2; x.font = '600 15px system-ui';
      const box = m.drag && m.drag.moved ? [m.drag.u0, m.drag.v0, m.drag.u1, m.drag.v1] : m.roiBox;
      if (box) { x.strokeStyle = '#fff'; x.setLineDash([6, 4]); x.strokeRect(Math.min(box[0], box[2]), Math.min(box[1], box[3]), Math.abs(box[2] - box[0]), Math.abs(box[3] - box[1])); x.setLineDash([]); }
      for (const p of m.pins || []) {
        x.strokeStyle = '#000'; x.lineWidth = 4; x.beginPath(); x.arc(p.u, p.v, 7, 0, 7); x.stroke();
        x.strokeStyle = '#fff'; x.lineWidth = 2; x.beginPath(); x.arc(p.u, p.v, 7, 0, 7); x.stroke();
        const t = `${p.k}: ${p.z ? `${p.z.toFixed(0)} mm` : 'hole'}`; const w = x.measureText(t).width;
        x.fillStyle = 'rgba(0,0,0,.65)'; x.fillRect(p.u + 10, p.v - 22, w + 8, 20); x.fillStyle = '#fff'; x.fillText(t, p.u + 14, p.v - 7);
      }
    },
    frame(m) {
      const s = m.latest; if (!s) return;
      const set = (k, v) => { const el = m.root.querySelector(`[data-p-r="${k}"]`); if (el && el.textContent !== v) el.textContent = v; };
      set('frame', s.frame === null ? '—' : `#${s.frame}${s.frozen ? ' (frozen)' : ''}`); set('fps', s.streaming ? `${num(s.fps)} Hz` : '—');
      set('exposure', num(s.exposure, 0)); set('gain', num(s.gain, 0)); set('laser', s.laser === null ? '—' : `${num(s.laser, 0)} mW`); set('fill', s.fill === null ? '—' : `${num(s.fill, 1)} %`);
      const mode = s.frozen ? 'Frozen' : s.streaming ? 'Streaming' : 'Stopped';
      if (m.token && m.modeEl.textContent !== mode) { m.modeEl.textContent = mode; m.modeEl.dataset.kind = s.streaming ? 'active' : ''; }
    },
  };
  Panels.probe = probe;

  const CSS = `
.cam-a { display: grid; grid-template-columns: minmax(0, 1fr) 240px; gap: 14px; align-items: start; }
@media (max-width: 1200px) { .cam-a { grid-template-columns: 1fr; } }
.cam-frame { position: relative; background: #111; border-radius: var(--io-radius-sm); overflow: hidden; aspect-ratio: 16 / 9; cursor: crosshair; outline: none; }
.cam-frame:focus-visible { outline: var(--io-focus-width) solid var(--io-focus); outline-offset: 2px; }
.cam-frame img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: fill; user-select: none; -webkit-user-drag: none; pointer-events: none; }
.cam-cross { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.cam-cross path { stroke: rgba(255,255,255,.75); stroke-width: .35; fill: none; vector-effect: non-scaling-stroke; }
.cam-off { position: absolute; inset: 0; display: grid; place-items: center; color: #bbb; font-size: 13px; }
.cam-off[hidden] { display: none; }
.cam-cap { position: absolute; left: 8px; bottom: 6px; color: #fff; font: 12px var(--io-font-mono); background: rgba(0,0,0,.55); padding: 2px 6px; border-radius: 3px; pointer-events: none; }
.cam-side h4:first-child { margin-top: 0; }
.cam-pad { display: grid; grid-template-columns: repeat(3, 40px); gap: 4px; }
.cam-pad .cmd-btn { padding: 5px 0; }
.cam-zoom { grid-template-columns: 70px 1fr 40px; }
.cam-name { flex: 1; min-width: 0; font: 12.5px var(--io-font-ui); padding: 4px 6px; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); background: var(--io-field); color: var(--io-text-strong); }
.cam-snap { display: flex; flex-direction: column; gap: 4px; }
.cam-snap img { width: 100%; aspect-ratio: 16 / 9; object-fit: cover; background: var(--io-control); border-radius: var(--io-radius-sm); }
.cam-snap img:not([src]) { display: none; }
.cam-tools { margin: 0 0 8px; }
.cam-probe { aspect-ratio: 4 / 3; max-height: 62vh; }
.cam-probe canvas { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.cam-probe[data-p-show="depth"] [data-p-rgb], .cam-probe[data-p-show="rgb"] [data-p-depth] { display: none; }
.cam-probe[data-p-show="blend"] [data-p-depth] { opacity: .5; }
.cam-probe-read { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.cam-big b { display: block; font: 600 22px var(--io-font-mono); color: var(--io-text-strong); }
.cam-big b.hole { color: var(--io-error-text); }
.cam-big span { font-size: 12.5px; color: var(--io-muted); }
.cam-pins { width: 100%; border-collapse: collapse; font: 12.5px var(--io-font-mono); }
.cam-pins th { text-align: left; font: 600 11px var(--io-font-ui); color: var(--io-muted); border-bottom: 1px solid var(--io-border); padding: 3px 6px; }
.cam-pins td { padding: 3px 6px; border-bottom: 1px solid var(--io-border-soft); }
.cam-select { font: 13px var(--io-font-ui); padding: 3px 6px; border: 1px solid var(--io-border); border-radius: var(--io-radius-sm); background: var(--io-field); color: var(--io-text-strong); }
.cmd-switch[disabled], .cmd-ctl input[disabled] { opacity: .45; cursor: not-allowed; }
.cmd-wps li .cmd-btn { padding: 2px 8px; }
`;
  if (typeof document !== 'undefined' && !document.querySelector('style[data-layout="command-cameras"]')) {
    const style = document.createElement('style'); style.dataset.layout = 'command-cameras'; style.textContent = CSS; document.head.appendChild(style);
  }
})(typeof window !== 'undefined' ? window : globalThis);
