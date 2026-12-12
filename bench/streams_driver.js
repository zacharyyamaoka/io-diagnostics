#!/usr/bin/env node
// The browser half of tests/test_acceptance_foxglove_latency.py and tools/bench_streams.py: drives a RUNNING io-monitor host in
// headless Chrome (never a visible window) the way a person does, and prints ONE JSON object.
//
//   node bench/streams_driver.js '{"base": "http://127.0.0.1:8893", "path": "host/usb6/port-6-2/usb-6-2", "kind": "camera", "seconds": 10}'
//
// The flow: open the app on the State tab of another row (`from`, default "host"), then CLICK the device's row in the tree
// (t0 = that click). The State tab stays selected across rows; when it is not, it is clicked too (t0 unchanged).
//
// What it measures, every number from the browser:
// - painted pictures, independently of the app: every animation frame draws each picture in a Stream panel (an <img> or a
//   <canvas>) into a 32x18 canvas and hashes it; a changed hash is a new picture on screen. First paint and painted fps.
// - capture-to-paint latency, from the app's own log: `window.IOLatencyLog`, entries {path, stream, stamp_ms, painted_ms}
//   (stamp = when the sensor took it, host clock, unix ms; painted = performance.timeOrigin + now at the paint). An app
//   without the log measures no latency: the caller must treat that as a failure, never a pass.
// - state updates, independently: a MutationObserver counts text changes in the State panel (value cells).
'use strict';

const PLAYWRIGHT = process.env.IO_DIAG_PLAYWRIGHT || '/home/bam/aruco-studio/web/node_modules/playwright';
const { chromium } = require(PLAYWRIGHT);

(async () => {
  const opts = JSON.parse(process.argv[2]);
  const seconds = opts.seconds || 10;
  const timeoutS = opts.timeoutS || 30;
  const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', headless: true,
    args: ['--no-first-run', '--disable-extensions', '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
      '--disable-backgrounding-occluded-windows'] });
  const out = { path: opts.path, kind: opts.kind || 'camera', seconds };
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    await page.goto(`${opts.base}/?sel=${encodeURIComponent(opts.from || 'host')}&page=state&view=tree`);
    const row = page.locator(`[role=treeitem][data-t6-path="${opts.path}"]`).first();
    await row.waitFor({ timeout: 30000 }).catch(() => { throw new Error(`the tree shows no row for ${opts.path} (it lists only what is plugged in and answering)`); });
    await page.evaluate(() => {
      const canvas = document.createElement('canvas');
      canvas.width = 32; canvas.height = 18;
      const g = canvas.getContext('2d', { willReadFrequently: true });
      const B = window.__bench = { t0: 0, first: {}, changes: {}, last: {}, dims: {}, mutations: [], logStart: 0 };
      const pictures = () => document.querySelectorAll('[data-cp-kind="stream"] img, [data-cp-kind="stream"] canvas, img[src*="/api/v1/frames"]');
      const loop = () => {
        for (const el of pictures()) {
          const src = el.getAttribute('src') || el.dataset.src || '';
          const key = el.dataset.stream || (src ? new URL(src, location.href).searchParams.get('stream') : '') || el.getAttribute('alt') || '?';
          if (B.changes[key] === undefined) { B.changes[key] = []; B.last[key] = null; }
          const w = el.naturalWidth || (el.tagName === 'CANVAS' ? el.width : 0);
          if (!w) continue;
          g.clearRect(0, 0, 32, 18);
          try { g.drawImage(el, 0, 0, 32, 18); } catch (_) { continue; }
          const px = g.getImageData(0, 0, 32, 18).data;
          if (!px.some((v) => v !== 0)) continue;  // a blank (not yet painted) canvas is no picture
          let hash = 0;
          for (let i = 0; i < px.length; i += 1) hash = (hash * 31 + px[i]) | 0;
          if (hash !== B.last[key]) {
            const now = performance.now();
            if (B.first[key] === undefined) { B.first[key] = now - B.t0; B.dims[key] = [w, el.naturalHeight || el.height]; }
            B.changes[key].push(now);
            B.last[key] = hash;
          }
        }
        requestAnimationFrame(loop);
      };
      new MutationObserver((records) => {
        const panel = document.querySelector('[data-d6-panel="state"]');
        if (!panel) return;
        const now = performance.now();
        for (const r of records) if (panel.contains(r.target) && r.type === 'characterData' || (r.type === 'childList' && panel.contains(r.target))) { B.mutations.push(now); break; }
      }).observe(document.body, { subtree: true, childList: true, characterData: true });
      requestAnimationFrame(loop);
    });
    await page.evaluate(() => { window.__bench.t0 = performance.now(); window.__bench.logStart = (window.IOLatencyLog || []).length; });
    await row.click();
    const tab = page.locator('[role=tab]', { hasText: /^State$/ }).first();
    await tab.waitFor({ timeout: 20000 });
    if ((await tab.getAttribute('aria-selected')) !== 'true') await tab.click();
    const started = Date.now();
    if (out.kind === 'camera') {
      for (;;) {  // wait for every stream panel's first picture (or the timeout)
        const state = await page.evaluate(() => ({ panels: document.querySelectorAll('[data-cp-kind="stream"]').length,
          first: Object.keys(window.__bench.first).length }));
        if (state.panels && state.first >= state.panels) break;
        if (Date.now() - started > timeoutS * 1000) break;
        await page.waitForTimeout(50);
      }
    } else {
      await page.waitForTimeout(2000);
    }
    const from = await page.evaluate(() => performance.now());
    await page.waitForTimeout(seconds * 1000);
    Object.assign(out, await page.evaluate(([from, seconds, path]) => {
      const B = window.__bench;
      const to = from + seconds * 1000;
      const streams = {};
      for (const key of Object.keys(B.changes)) {
        const inWindow = B.changes[key].filter((t) => t >= from && t <= to);
        streams[key] = { first_paint_ms: B.first[key] === undefined ? null : Math.round(B.first[key]),
          painted_fps: Math.round((inWindow.length / seconds) * 10) / 10, size: B.dims[key] || null };
      }
      // the app's own capture-to-paint log (absent in an app that does not keep one)
      const origin = performance.timeOrigin;
      const log = (window.IOLatencyLog || []).slice(B.logStart).filter((e) => e.path === path);
      const latency = {};
      for (const e of log) {
        const at = e.painted_ms - origin;
        const entry = latency[e.stream] = latency[e.stream] || { first_ms: null, samples: [] };
        if (entry.first_ms === null) entry.first_ms = Math.round(at - B.t0);
        if (at >= from && at <= to) entry.samples.push(Math.round((e.painted_ms - e.stamp_ms) * 10) / 10);
      }
      const mutations = B.mutations.filter((t) => t >= from && t <= to);
      return { streams, latency, has_log: Array.isArray(window.IOLatencyLog),
        state_mutations_per_s: Math.round((mutations.length / seconds) * 10) / 10 };
    }, [from, seconds, opts.path]));
    if (opts.screenshot) await page.screenshot({ path: opts.screenshot });
  } catch (error) {
    out.error = String(error && error.message || error);
  } finally {
    await browser.close();
  }
  process.stdout.write(JSON.stringify(out) + '\n');
})();
