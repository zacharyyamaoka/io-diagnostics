/* Shared, frozen contract for the State / Configuration proposals (2026-12-11).
 * Every variant renders the SAME generic records (window.FIXTURE from fixture.js) through these helpers.
 * A variant may not special-case a moteus key: whatever it does must work for any driver's dot-named rows
 * (gate G1, "no per-driver layout"). WHY dot-notation trees: Zach 2026-10-24 "tview has groupings ... dot
 * notation arm.servo.current and you can parse a folder structure from that"; again 2026-12-11 "it's very
 * important that we're kind of using like a nested model here".
 *
 * API (window.SC):
 *   SC.fx                         the fixture {entity, config[], state[], config_source, state_source}
 *   SC.tree(rows, opts)           -> root {name, path, children[], rows[] (leaf rows directly here), count}
 *                                    folders from the dot path; a chain of single-folder folders is joined
 *                                    ("sources.0" -> one node) when opts.compact !== false; natural sort.
 *   SC.leafName(row, node)        the key minus its folder path
 *   SC.value(row)                 current value of a state row (null = nan)
 *   SC.history(row)               array of {t, v} (last 120 s at 10 Hz) for numeric state rows
 *   SC.isNumeric(row)             true when the row has a numeric value
 *   SC.moving(row)                true when the value changed in the last 10 s
 *   SC.fmt(row, v)                display text: numbers 4 significant, enums "10 · position", null "nan"
 *   SC.level(row, v)              "warn" | "error" | null from warn_/error_ limits
 *   SC.stats(row, seconds)        {min, max, now, mean} over the window
 *   SC.spark(row, w, h)           SVG string sparkline of the last 30 s
 *   SC.chart(canvas, series, o)   draw series [{row, color?}] with axes; o.seconds window (default 60)
 *   SC.onTick(fn)                 called after every 10 Hz tick (state values moved)
 *   SC.paused / SC.pause(bool)    freeze the live feed
 *   Config editing (the edit-session semantics of docs/state-config-v1.md §8, simulated in-page):
 *   SC.setConfig(key, value)      live key: value changes now (unsaved when != stored);
 *                                 restart key: held as r.pending_restart (RAM) -- runs only after Save + Restart
 *   SC.restart()                  every row runs its stored value (unsaved RAM changes are lost)
 *   SC.cfgStatus(row)             {changedFromDefault, unsaved, pendingRestart, differsExpected}
 *   SC.counts()                   {unsaved, pendingRestart, nonDefault}
 *   SC.save() / SC.revert() / SC.restart() / SC.onConfig(fn)
 *   Page chrome:
 *   SC.shell({variant, title})    builds header + five tabs; returns {state, config} pane elements;
 *                                 ?tab=state|config, ?mode=light|dark honoured; SC.setTab(id)
 *   SC.walk(steps)                manual walkthrough bar; steps [{label, caption, tab, target, run()}];
 *                                 SC.walkTo(i) from a direct control keeps it in sync; ?step=N opens there.
 *                                 Also answers the babble deck's postMessage protocol (br: step / ready / state).
 */
(function () {
  "use strict";
  var fx = window.FIXTURE, SC = { fx: fx };
  var HZ = 10, KEEP = 120 * HZ, t0 = Date.now() / 1000 - 120;
  var hist = {}, ticks = [], cfgFns = [];

  function natural(a, b) { return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" }); }

  SC.tree = function (rows, opts) {
    opts = opts || {};
    var root = { name: "", path: "", children: [], rows: [], count: 0 };
    rows.forEach(function (row) {
      var parts = row.key.split("."), node = root;
      for (var i = 0; i < parts.length - 1; i++) {
        var p = parts.slice(0, i + 1).join("."), next = null;
        for (var j = 0; j < node.children.length; j++) if (node.children[j].path === p) { next = node.children[j]; break; }
        if (!next) { next = { name: parts[i], path: p, children: [], rows: [], count: 0 }; node.children.push(next); }
        node = next;
      }
      node.rows.push(row);
    });
    function finish(n) {
      n.children.forEach(finish);
      if (opts.compact !== false) {
        n.children = n.children.map(function (c) {
          while (c.rows.length === 0 && c.children.length === 1) {
            var g = c.children[0]; c = { name: c.name + "." + g.name, path: g.path, children: g.children, rows: g.rows, count: g.count };
          }
          return c;
        });
      }
      n.children.sort(function (a, b) { return natural(a.name, b.name); });
      if (opts.sort !== false) n.rows.sort(function (a, b) { return natural(a.key, b.key); });
      n.count = n.rows.length + n.children.reduce(function (s, c) { return s + c.count; }, 0);
    }
    finish(root);
    return root;
  };
  SC.leafName = function (row, node) { return node && node.path ? row.key.slice(node.path.length + 1) : row.key; };

  function sample(row, t) {
    if (row.kind !== "wave") return row.value;
    var w = row.wave, ph = (w.phase || 0) * Math.PI / 2, x = 2 * Math.PI * w.hz * t + ph;
    var v = w.mid + w.amp * Math.sin(x) + w.amp * 0.04 * Math.sin(x * 7.3 + 1.1);
    return Math.abs(w.mid) > 100 ? Math.round(v) : v;
  }
  SC.isNumeric = function (row) { var v = SC.value(row); return typeof v === "number"; };
  SC.value = function (row) { var h = hist[row.key]; return h && h.length ? h[h.length - 1].v : sample(row, Date.now() / 1000 - t0); };
  SC.history = function (row) { return hist[row.key] || []; };
  SC.moving = function (row) {
    var h = hist[row.key]; if (!h || h.length < 2) return false;
    var last = h[h.length - 1].v, from = Math.max(0, h.length - 10 * HZ);
    for (var i = from; i < h.length; i++) if (h[i].v !== last) return true;
    return false;
  };
  function push(t) {
    fx.state.forEach(function (row) {
      var v = sample(row, t), h = hist[row.key] || (hist[row.key] = []);
      if (typeof v !== "number") { if (!h.length) h.push({ t: t, v: v }); else h[h.length - 1] = { t: t, v: v }; return; }
      h.push({ t: t, v: v }); if (h.length > KEEP) h.shift();
    });
  }
  for (var k = KEEP; k > 0; k--) push(120 - k / HZ);
  SC.paused = false;
  SC.pause = function (on) { SC.paused = !!on; };
  setInterval(function () { if (SC.paused) return; push(Date.now() / 1000 - t0); ticks.forEach(function (fn) { fn(); }); }, 1000 / HZ);
  SC.onTick = function (fn) { ticks.push(fn); };

  SC.fmt = function (row, v) {
    if (v === undefined) v = SC.value(row);
    if (v === null || v === undefined || (typeof v === "number" && isNaN(v))) return "nan";
    if (typeof v !== "number") return String(v);
    var text;
    if (Number.isInteger(v)) text = v.toLocaleString("en-US");
    else { var a = Math.abs(v); text = a >= 1000 ? v.toFixed(0) : a >= 100 ? v.toFixed(1) : a >= 1 ? v.toFixed(3) : v.toPrecision(3); }
    if (row.meanings && row.meanings[String(v)] !== undefined) text += " · " + row.meanings[String(v)];
    return text;
  };
  SC.level = function (row, v) {
    if (v === undefined) v = SC.value(row); if (typeof v !== "number") return null;
    if ((row.error_high != null && v > row.error_high) || (row.error_low != null && v < row.error_low)) return "error";
    if ((row.warn_high != null && v > row.warn_high) || (row.warn_low != null && v < row.warn_low)) return "warn";
    return null;
  };
  SC.stats = function (row, seconds) {
    var h = SC.history(row), from = h.length ? h[h.length - 1].t - (seconds || 60) : 0, min = Infinity, max = -Infinity, s = 0, n = 0;
    h.forEach(function (p) { if (p.t >= from && typeof p.v === "number") { min = Math.min(min, p.v); max = Math.max(max, p.v); s += p.v; n++; } });
    return { min: n ? min : null, max: n ? max : null, mean: n ? s / n : null, now: SC.value(row) };
  };
  SC.spark = function (row, w, h) {
    w = w || 120; h = h || 18;
    var pts = SC.history(row).slice(-30 * HZ).filter(function (p) { return typeof p.v === "number"; });
    if (pts.length < 2) return '<svg class="spark" width="' + w + '" height="' + h + '"></svg>';
    var lo = Infinity, hi = -Infinity; pts.forEach(function (p) { lo = Math.min(lo, p.v); hi = Math.max(hi, p.v); });
    if (hi - lo < 1e-12) { hi += 1; lo -= 1; }
    var t0s = pts[0].t, span = pts[pts.length - 1].t - t0s || 1, d = "";
    pts.forEach(function (p, i) { d += (i ? "L" : "M") + ((p.t - t0s) / span * (w - 3)).toFixed(1) + " " + (h - 2 - (p.v - lo) / (hi - lo) * (h - 4)).toFixed(1); });
    var last = pts[pts.length - 1];
    return '<svg class="spark" width="' + w + '" height="' + h + '" aria-hidden="true"><path d="' + d + '"/><circle r="1.8" cx="' + (w - 3) + '" cy="' + (h - 2 - (last.v - lo) / (hi - lo) * (h - 4)).toFixed(1) + '"/></svg>';
  };
  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  SC.colors = function () { return ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6"].map(css); };
  SC.chart = function (canvas, series, o) {
    o = o || {}; var seconds = o.seconds || 60, dpr = window.devicePixelRatio || 1;
    var W = canvas.clientWidth || 600, H = o.height || canvas.clientHeight || 200;
    canvas.width = W * dpr; canvas.height = H * dpr; canvas.style.height = H + "px";
    var g = canvas.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    var pal = SC.colors(), now = Date.now() / 1000 - t0, lo = Infinity, hi = -Infinity;
    var data = series.map(function (s, i) {
      var pts = SC.history(s.row).filter(function (p) { return p.t >= now - seconds && typeof p.v === "number"; });
      pts.forEach(function (p) { lo = Math.min(lo, p.v); hi = Math.max(hi, p.v); });
      return { pts: pts, color: s.color || pal[i % pal.length] };
    });
    if (!isFinite(lo)) { lo = 0; hi = 1; } if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
    var pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    var L = 52, R = 10, T = 8, B = 20, pw = W - L - R, ph = H - T - B;
    g.font = "11px " + css("--mono"); g.fillStyle = css("--muted"); g.strokeStyle = css("--chart-grid"); g.lineWidth = 1;
    for (var i = 0; i <= 4; i++) {
      var y = T + ph * i / 4, v = hi - (hi - lo) * i / 4;
      g.beginPath(); g.moveTo(L, y + .5); g.lineTo(W - R, y + .5); g.stroke();
      g.textAlign = "right"; g.fillText(Math.abs(v) >= 100 ? v.toFixed(0) : v.toPrecision(3), L - 6, y + 4);
    }
    g.textAlign = "center";
    for (var s = 0; s <= 4; s++) { var x = L + pw * s / 4; g.fillText(s === 4 ? "now" : "−" + Math.round(seconds * (4 - s) / 4) + " s", x, H - 5); }
    data.forEach(function (d) {
      g.strokeStyle = d.color; g.lineWidth = 1.5; g.beginPath();
      d.pts.forEach(function (p, j) { var x = L + (p.t - (now - seconds)) / seconds * pw, y = T + (hi - p.v) / (hi - lo) * ph; j ? g.lineTo(x, y) : g.moveTo(x, y); });
      g.stroke();
    });
  };

  /* ---- configuration (simulated edit session) ---- */
  var byKey = {}; fx.config.forEach(function (r) { byKey[r.key] = r; if (r.stored === undefined) r.stored = r.value; });
  SC.cfg = function (key) { return byKey[key]; };
  function eq(a, b) { if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b)); return String(a) === String(b); }
  SC.cfgStatus = function (r) {
    var ram = r.pending_restart !== undefined ? r.pending_restart : r.value;
    return { changedFromDefault: !eq(ram, r.default), unsaved: !eq(ram, r.stored), pendingRestart: r.pending_restart !== undefined,
             differsExpected: r.expected !== undefined && !eq(r.value, r.expected) };
  };
  SC.counts = function () {
    var c = { unsaved: 0, pendingRestart: 0, nonDefault: 0, live: 0, restart: 0 };
    fx.config.forEach(function (r) { var s = SC.cfgStatus(r); if (s.unsaved) c.unsaved++; if (s.pendingRestart) c.pendingRestart++; if (s.changedFromDefault) c.nonDefault++; c[r.applies]++; });
    return c;
  };
  function fire() { cfgFns.forEach(function (fn) { fn(); }); }
  SC.onConfig = function (fn) { cfgFns.push(fn); };
  SC.setConfig = function (key, value) {
    var r = byKey[key]; if (!r) return;
    if (typeof r.value === "number" || r.type !== "string") { var n = Number(value); if (value !== "nan" && !isNaN(n)) value = n; }
    if (r.applies === "restart") r.pending_restart = value; else r.value = value;
    fire();
  };
  SC.save = function () { fx.config.forEach(function (r) { r.stored = r.pending_restart !== undefined ? r.pending_restart : r.value; }); fire(); };
  SC.revert = function () { fx.config.forEach(function (r) { r.value = r.stored; delete r.pending_restart; }); fire(); };
  // WHY restart = "the board runs what it stored": moteus keeps conf set in RAM and loads flash at boot, so a
  // restart-only key must be saved first; an unsaved live change is lost by a restart (said in the UI).
  SC.restart = function () { fx.config.forEach(function (r) { r.value = r.stored; delete r.pending_restart; }); fire(); };

  /* ---- page chrome ---- */
  var params = new URLSearchParams(location.search), panes = {}, tabBtns = {};
  document.documentElement.dataset.mode = params.get("mode") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  SC.setTab = function (id) {
    Object.keys(panes).forEach(function (k) { panes[k].classList.toggle("on", k === id); tabBtns[k].setAttribute("aria-selected", k === id); });
    SC.tab = id; window.dispatchEvent(new CustomEvent("sc-tab", { detail: id }));
  };
  SC.shell = function (o) {
    if (!document.body) document.documentElement.appendChild(document.createElement("body"));
    var e = fx.entity, page = document.createElement("div"); page.className = "sc-page";
    page.innerHTML = '<header class="sc-head"><div class="sc-title"><h1>' + e.name + '</h1><span class="sc-badge ok">OK</span>' +
      '<span class="muted" style="margin-left:auto;font-size:12px">' + (o.variant || "") + '</span></div>' +
      '<div class="sc-sub"><span><b>' + e.link + '</b></span><span>heard 1 s ago</span><span>serial <b class="mono">' + e.serial +
      '</b></span><span>firmware <b class="mono">' + e.firmware + '</b></span><span>motor <b>' + e.motor + '</b></span></div>' +
      '<nav class="sc-tabs" role="tablist"></nav></header><main class="sc-body"></main>';
    var nav = page.querySelector(".sc-tabs"), body = page.querySelector(".sc-body");
    [["diagnostics", "Diagnostics"], ["state", "State"], ["config", "Configuration"], ["log", "Log"], ["utilities", "Utilities"]].forEach(function (t) {
      var b = document.createElement("button"); b.className = "sc-tab"; b.textContent = t[1]; b.setAttribute("role", "tab");
      if (t[0] === "state" || t[0] === "config") { b.onclick = function () { SC.setTab(t[0]); }; tabBtns[t[0]] = b; var p = document.createElement("section"); p.className = "sc-pane"; p.id = "pane-" + t[0]; body.appendChild(p); panes[t[0]] = p; }
      else { b.disabled = true; b.title = "not part of this round"; }
      nav.appendChild(b);
    });
    var tools = document.createElement("div"); tools.className = "sc-tools";
    tools.innerHTML = '<button class="sc-btn" id="sc-mode" title="Switch light / dark"></button>';
    function label() { tools.querySelector("#sc-mode").textContent = document.documentElement.dataset.mode === "dark" ? "Light" : "Dark"; }
    nav.appendChild(tools);
    tools.querySelector("#sc-mode").onclick = function () { var r = document.documentElement; r.dataset.mode = r.dataset.mode === "dark" ? "light" : "dark"; label(); window.dispatchEvent(new Event("sc-mode")); };
    label();
    document.body.appendChild(page);
    SC.setTab(params.get("tab") === "config" ? "config" : "state");
    return { state: panes.state, config: panes.config, tools: tools };
  };

  /* ---- manual walkthrough (Back / Next / chips; never autoplays) ---- */
  var steps = [], at = 0, bar = null, inFrame = window.parent !== window;
  function clearTarget() { document.querySelectorAll(".sc-target").forEach(function (el) { el.classList.remove("sc-target"); }); }
  function show(i, why) {
    at = Math.max(0, Math.min(steps.length - 1, i)); var s = steps[at];
    if (s.tab) SC.setTab(s.tab);
    if (s.run) s.run();
    clearTarget();
    setTimeout(function () { var el = s.target && document.querySelector(s.target); if (el) { el.classList.add("sc-target"); el.scrollIntoView({ block: "nearest" }); } }, 30);
    if (bar) {
      bar.querySelectorAll(".chip").forEach(function (c, j) { c.classList.toggle("on", j === at); });
      bar.querySelector(".cap").textContent = (at + 1) + "/" + steps.length + " · " + s.caption;
    }
    if (inFrame && why !== "deck") window.parent.postMessage({ br: "state", index: at }, "*");
  }
  SC.walk = function (list) {
    steps = list; bar = document.createElement("div"); bar.className = "sc-walk";
    bar.innerHTML = '<button class="sc-btn" data-w="back">‹ Back</button><div class="chips"></div><span class="cap"></span><button class="sc-btn" data-w="next">Next ›</button><button class="hide" title="Hide the walkthrough">–</button>';
    var chips = bar.querySelector(".chips");
    steps.forEach(function (s, j) { var c = document.createElement("button"); c.className = "chip"; c.textContent = s.label; c.onclick = function () { show(j); }; chips.appendChild(c); });
    bar.querySelector('[data-w="back"]').onclick = function () { show(at - 1); };
    bar.querySelector('[data-w="next"]').onclick = function () { show(at + 1); };
    bar.querySelector(".hide").onclick = function () { bar.classList.toggle("min"); };
    document.body.appendChild(bar);
    var start = parseInt(params.get("step") || "0", 10);
    setTimeout(function () { show(isNaN(start) ? 0 : start, "init"); if (inFrame) window.parent.postMessage({ br: "ready" }, "*"); }, 60);
  };
  SC.walkTo = function (i) { show(i); };
  SC.walkSync = function (i) { // a direct control reached step i's state: move the bar without re-running it
    at = i; if (!bar) return; bar.querySelectorAll(".chip").forEach(function (c, j) { c.classList.toggle("on", j === at); });
    bar.querySelector(".cap").textContent = (at + 1) + "/" + steps.length + " · " + steps[at].caption; clearTarget();
    if (inFrame) window.parent.postMessage({ br: "state", index: at }, "*");
  };
  window.addEventListener("message", function (e) { var d = e.data; if (d && d.br === "step" && typeof d.index === "number") show(d.index, "deck"); });
  window.SC = SC;
})();
