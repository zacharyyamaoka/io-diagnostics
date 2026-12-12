#!/usr/bin/env node
// The embed's half of the Foxglove-latency ruler (tests/test_acceptance_foxglove_latency.py, bench/streams_driver.js): the
// same flow and the same numbers, measured on the demo page's EMBEDDED viewer instead of RobotDx's own State tab.
//
//   node prototypes/foxglove-embed/bench_embed.js '{"base": "http://127.0.0.1:8830", "path": "host/usb6/port-6-2/usb-6-2", "kind": "camera", "seconds": 10}'
//
// Flow: open the demo on no device, then CLICK the device's row (t0 = that click). Headless Chrome, never a window.
// What it measures, from inside the viewer's frame (Lichtblick, served same-origin, so this script can see into it):
// - each data message on the panels' topics, from an independent second client of the same recorder (receiver below):
//   its arrival time and the sensor's capture stamp (protobuf Timestamp of a foxglove.CompressedImage / RawImage;
//   `header.stamp` of a JSON message), per topic;
// - painted pictures, independently of the viewer: every animation frame each Image panel's canvas is drawn into a
//   320x180 canvas and hashed; a changed hash is a new picture on screen (first paint, painted fps). WHY the WebGL canvases
//   are created with preserveDrawingBuffer here: without it a read outside the viewer's own render task is blank;
// - capture-to-paint: a paint's time minus the capture stamp of the newest message on that panel's topic received
//   before it (host clock both: the stamp is unix time, the paint performance.timeOrigin + now);
// - state: a MutationObserver counts text changes in each board's Raw Messages panel; its latency likewise.
// The thresholds are the ruler's (<= 500 ms first, <= 100 ms p95, >= 27 fps, >= 10 Hz); this prints numbers only.
'use strict';

const PLAYWRIGHT = process.env.IO_DIAG_PLAYWRIGHT || '/home/bam/aruco-studio/web/node_modules/playwright';
const { chromium } = require(PLAYWRIGHT);

const INSTRUMENT = ({ known, hash }) => {
  if (!location.pathname.startsWith('/lichtblick')) return;
  const B = window.__emb = { topics: {}, subs: {}, recv: {}, paints: {}, uploads: {}, mutations: {}, first: {} };
  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (type, options) {
    if (hash && /webgl/.test(type)) options = Object.assign({}, options, { preserveDrawingBuffer: true });
    return getContext.call(this, type, options);
  };
  // Each picture the viewer uploads to the GPU (a texImage2D / texSubImage2D on an Image panel's canvas), counted beside
  // the hash: WHY both, a dark room's frames differ too little for a hash to see every one (lights off, 2026-12-12 05:00)
  for (const Ctx of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) {
    if (!Ctx) continue;
    for (const name of ['texImage2D', 'texSubImage2D']) {
      const original = Ctx.prototype[name];
      Ctx.prototype[name] = function (...args) {
        const source = args[args.length - 1];
        const big = source && (source.width > 64 || source.videoWidth > 64 || source.displayWidth > 64 || (args.length >= 9 && args[3] > 64));
        if (big) (B.uploads[this.canvas.__panel || '?'] ||= []).push(performance.timeOrigin + performance.now());
        return original.apply(this, args);
      };
    }
  }
  // WHY by the topic a panel shows, not its id: Lichtblick gives an imported layout's panels ids of its own
  B.titleOf = (root) => {
    const text = root.textContent || '';
    const found = known.filter((t) => text.includes(t)).sort((a, b) => b.length - a.length)[0];
    return found || root.getAttribute('data-testid').split(' ')[1];
  };
  const probe = document.createElement('canvas'); probe.width = 320; probe.height = 180;
  const g = probe.getContext('2d', { willReadFrequently: true });
  const last = {};
  const loop = () => {
    const now = performance.timeOrigin + performance.now();
    for (const root of document.querySelectorAll('[data-testid^="panel-mouseenter-container Image!"]')) {
      const id = B.titleOf(root);
      for (const canvas of root.querySelectorAll('canvas')) {
        canvas.__panel = id;
        if (!canvas.width || !hash) continue;
        g.clearRect(0, 0, 320, 180);
        try { g.drawImage(canvas, 0, 0, 320, 180); } catch (_) { continue; }
        const px = g.getImageData(0, 0, 320, 180).data;
        let h = 0, sum = 0;
        for (let i = 0; i < px.length; i += 1) { h = (h * 31 + px[i]) | 0; sum += px[i]; }
        if (sum === 0) continue;  // a blank canvas is no picture
        if (h !== last[id]) { last[id] = h; (B.paints[id] ||= []).push(now); }
      }
    }
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  const watch = () => {
    for (const root of document.querySelectorAll('[data-testid^="panel-mouseenter-container RawMessages!"]')) {
      if (root.__watched) continue;
      root.__watched = true;
      const id = B.titleOf(root);
      new MutationObserver(() => (B.mutations[id] ||= []).push(performance.timeOrigin + performance.now()))
        .observe(root, { characterData: true, childList: true, subtree: true });
    }
  };
  setInterval(watch, 50);
};

// The independent receiver: a second foxglove.sdk.v1 client on the same recorder, subscribed to the same topics, records
// each message's arrival (host clock) and capture stamp. WHY outside the viewer: Lichtblick opens its WebSocket in a Web
// Worker, where a page script cannot reach; the server sends one message to every subscriber at once on loopback.
const varint = (bytes, at) => { let value = 0, shift = 0, byte; do { byte = bytes[at.i++]; value += (byte & 0x7f) * 2 ** shift; shift += 7; } while (byte & 0x80); return value; };
function stampOf(bytes, schema) {
  if (schema && schema.startsWith('foxglove.')) {
    if (bytes[0] !== 0x0a) return null;
    const at = { i: 1 }; const end = varint(bytes, at) + at.i; let sec = 0, nsec = 0;
    while (at.i < end) { const key = varint(bytes, at); const v = varint(bytes, at); if (key >> 3 === 1) sec = v; else if (key >> 3 === 2) nsec = v; }
    return (sec + nsec / 1e9) * 1000;
  }
  try { const m = JSON.parse(Buffer.from(bytes).toString()); const s = m && m.header && m.header.stamp; return s > 1e9 ? s * 1000 : null; } catch (_) { return null; }
}
function receiver(url, topics) {
  const recv = {}; const channels = {};
  const ws = new WebSocket(url, ['foxglove.sdk.v1']);
  ws.binaryType = 'arraybuffer';
  ws.onmessage = (event) => {
    const now = Date.now();
    if (typeof event.data === 'string') {
      const m = JSON.parse(event.data);
      if (m.op !== 'advertise') return;
      const wanted = m.channels.filter((c) => topics.includes(c.topic) && !channels[c.id]);
      for (const c of wanted) channels[c.id] = c;
      if (wanted.length) ws.send(JSON.stringify({ op: 'subscribe', subscriptions: wanted.map((c) => ({ id: c.id, channelId: c.id })) }));
      return;
    }
    const bytes = new Uint8Array(event.data);
    if (bytes[0] !== 1) return;
    const channel = channels[new DataView(event.data).getUint32(1, true)];
    // WHY the log time as a fallback: a board's ServoState header.stamp is monotonic (driver_moteus), not unix; the
    // recorder's log time (the data frame's u64 ns) is when the deployment wrote it, the closest unix stamp there is
    const logTime = Number(new DataView(event.data).getBigUint64(5, true)) / 1e6;
    if (channel) (recv[channel.topic] ||= []).push([now, stampOf(bytes.subarray(13), channel.schemaName) || (logTime > 1e12 ? logTime : null)]);
  };
  return { recv, close: () => ws.close() };
}

const p95 = (values) => { const s = [...values].sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.ceil(0.95 * s.length) - 1)] : null; };
const round = (v) => (v === null || v === undefined ? null : Math.round(v * 10) / 10);

(async () => {
  const opts = JSON.parse(process.argv[2]);
  const seconds = opts.seconds || 10;
  // `headed` (run under xvfb-run, never a visible window): Chrome's real GPU path instead of headless's
  const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', headless: !opts.headed,
    args: ['--no-first-run', '--disable-extensions', '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
      '--disable-backgrounding-occluded-windows', ...(opts.chromeArgs || [])] });
  const out = { path: opts.path, kind: opts.kind || 'camera', viewer: 'lichtblick', seconds };
  try {
    const page = await browser.newPage({ viewport: { width: 1500, height: 900 } });
    const layout = await (await fetch(`${opts.base}/demo/layout?path=${encodeURIComponent(opts.path)}`)).json();
    if (layout.error) throw new Error(layout.error);
    // WHY `hash` can be off: reading a WebGL canvas back every frame stalls the GPU and slows the viewer it measures;
    // the GPU-upload count alone does not touch the pixels
    await page.addInitScript(INSTRUMENT, { known: Object.keys(layout.channels), hash: opts.hash !== false });
    const topicOf = {};
    for (const [id, config] of Object.entries(layout.layout.configById)) {
      topicOf[id] = (config.imageMode && config.imageMode.imageTopic) || (config.topicPath || '').replace(/^"|"$/g, '') || null;
    }
    await page.goto(`${opts.base}/?viewer=lichtblick&device=`);
    const row = page.locator(`#devices li[data-path="${opts.path}"]`);
    await row.waitFor({ timeout: 20000 });
    if (opts.from) {  // warm: the viewer has loaded once already (another device), as when a person moves between rows
      await page.locator(`#devices li[data-path="${opts.from}"]`).click();
      await page.waitForTimeout(8000);
    }
    await page.waitForTimeout(1500);  // the page settled: the click below is the person's
    const wanted = Object.values(topicOf).filter((t) => t && /(compressed|current_state|depth)$/.test(t));
    const probe = receiver(layout.ws, wanted);
    const t0 = await page.evaluate(() => performance.timeOrigin + performance.now());
    await row.click();
    await page.waitForTimeout(1000 * (seconds + 3));
    probe.close();
    const frame = page.frames().find((f) => f.url().includes('/lichtblick/') && !f.isDetached());
    if (!frame) throw new Error('no viewer frame');
    const B = await frame.evaluate(() => window.__emb);
    B.recv = probe.recv;
    const start = t0 + 3000;  // the window: after the first 3 s (first paint is measured from t0 separately)
    out.streams = {}; out.latency = {}; out.received = {}; out.state = {};
    for (const [topic, list] of Object.entries(B.recv)) {
      const inWindow = list.filter(([at]) => at >= start);
      const lat = inWindow.map(([at, stamp]) => (stamp ? at - stamp : null)).filter((v) => v !== null);
      out.received[topic] = { msgs_per_s: round(inWindow.length / seconds), capture_to_receive_p50: round(lat.sort((a, b) => a - b)[Math.floor(lat.length / 2)]), capture_to_receive_p95: round(p95(lat)), first_ms: round(list[0][0] - t0) };
    }
    for (const id of new Set([...Object.keys(B.paints), ...Object.keys(B.uploads)])) {
      if (id === '?') continue;
      // the picture's paint times: the hash's when it ran, else each GPU upload (a new picture handed to the screen)
      const paints = B.paints[id] && B.paints[id].length ? B.paints[id] : (B.uploads[id] || []);
      const topic = topicOf[id] || id; const recv = B.recv[topic] || [];
      const inWindow = paints.filter((at) => at >= start);
      const samples = [];
      for (const at of inWindow) {
        let newest = null;
        for (const [arrived, stamp] of recv) { if (arrived <= at) newest = stamp; else break; }
        if (newest) samples.push(at - newest);
      }
      const uploads = (B.uploads[id] || []).filter((at) => at >= start);
      out.streams[topic || id] = { measured_by: B.paints[id] && B.paints[id].length ? 'pixel hash' : 'GPU uploads', first_paint_ms: round(paints[0] - t0), painted_fps: round(inWindow.length / seconds),
        uploaded_fps: round(uploads.length / seconds), first_upload_ms: round(((B.uploads[id] || [])[0] || NaN) - t0) };
      out.latency[topic || id] = { samples: samples.map(round), p50: round(samples.sort((a, b) => a - b)[Math.floor(samples.length / 2)]), p95: round(p95(samples)) };
    }
    for (const [id, times] of Object.entries(B.mutations)) {
      const topic = topicOf[id] || id; if (!topic || !/current_state$/.test(topic)) continue;
      const recv = B.recv[topic] || [];
      const inWindow = times.filter((at) => at >= start);
      const samples = [];
      let lastStamp = null;
      for (const at of inWindow) {
        let newest = null;
        for (const [arrived, stamp] of recv) { if (arrived <= at) newest = stamp; else break; }
        if (newest && newest !== lastStamp) { samples.push(at - newest); lastStamp = newest; }  // one paint per new message
      }
      out.state[topic] = { first_ms: round(times[0] - t0), updates_per_s: round(samples.length / seconds), mutations_per_s: round(inWindow.length / seconds), p95: round(p95(samples)) };
    }
    if (opts.screenshot) await page.screenshot({ path: opts.screenshot });
    out.gpu = await page.evaluate(() => { const c = document.createElement('canvas').getContext('webgl2'); const d = c && c.getExtension('WEBGL_debug_renderer_info'); return d ? c.getParameter(d.UNMASKED_RENDERER_WEBGL) : null; });
  } catch (error) {
    out.error = String(error && error.stack || error);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
