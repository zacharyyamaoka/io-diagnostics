#!/usr/bin/env node
// "Open in Rerun" and "Open in Foxglove" on the RobotDx page (io_diagnostics/web/dx/, the default page), in the REAL page on a fixture
// host with a fixture discovery doc (what the always-on data recorder writes), headless Chrome. Written before the page's code.
//
// Zach, 2026-12-11: within RobotDx every device ALWAYS has a button "Open in Rerun" and "Open in Foxglove". "Always": a device no
// recorder streams still shows both, disabled, with the reason in plain words beside them; never hidden. Every claim is measured
// (getBoundingClientRect), never "the element exists".
//
//   /usr/bin/node /home/bam/io-diagnostics/tests/test_dx_open_in_viewers.js
//
// The host is `cli.py serve --fixture F1 --plugins <the two stdlib fixture plugins> --port 0 --no-udev` (entity_harness.js): no
// hardware, never :8820-8822. The recorder is this test rewriting a scratch rerun.json every second (RERUN_DISCOVERY).
'use strict';

const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check, fs, os, path, BOARD, BOARD2, CAMERA, ADAPTER } = H;

const CAMERA_KEY = 'usb:8086:0b5b:219323070276';   // the fixture RealSense: its identity serial (test_rerun_link_page.js)
const CAMERA_URL = 'http://127.0.0.1:9876/?entity=d405';
const BOARD_URL = 'http://127.0.0.1:9876/?entity=can_1';
const CELL_URL = 'http://127.0.0.1:9876/?entity=cell';
const START_CMD = 'data-recorder run --config rigs/bam_arm.toml';
const WS = 'ws://127.0.0.1:8765';
// the recorder's own link for WS (data_recorder sinks.open_in_foxglove), written out: the oracle
const FOX_OPEN = 'https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=ws%3A%2F%2F127.0.0.1%3A8765';
const SHOTS = '/home/bam/bam_ws/src/core/io-monitor/reports/media/dx-open-in-viewers-2026-12-11';
const NO_RECORDER = /no recorder is streaming this device/i;

function recorder(file, boardKey) {
  const write = () => fs.writeFileSync(file, JSON.stringify({
    schema: 'rerun-discovery/1', updated: Date.now() / 1000, viewer_url: 'http://127.0.0.1:9876', cell_url: CELL_URL, start_cmd: START_CMD,
    foxglove: { url: WS, port: 8765, requested_port: 8765, open: FOX_OPEN, channels: ['/devices/d405/color', '/devices/d405/depth', '/devices/can_1', '/events'] },
    devices: [
      { key: CAMERA_KEY, label: 'RealSense D405', entity_root: '/devices/d405', url: CAMERA_URL, live: true, last_t: Date.now() / 1000 },
      { key: boardKey, label: 'CAN 1', entity_root: '/devices/can_1', url: BOARD_URL, live: false, last_t: Date.now() / 1000 - 60 },
    ] }));
  write();
  return setInterval(write, 1000);
}

// the two controls in the entity's header, as drawn: tag, href, disabled, the reason on screen, their boxes
const openBar = (page) => page.evaluate(() => {
  const group = document.querySelector('#dx-open');
  if (!group) return null;
  // the "Open in ▾" menu (docs/peps/0026): Rerun / Foxglove are its web rows, read with the menu open
  const caret = group.querySelector('[data-open-in-caret]');
  if (caret && caret.getAttribute('aria-expanded') !== 'true') caret.click();
  const one = (which) => {
    const el = group.querySelector(`[data-open-in-item="${which}_web"]`);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return { tag: el.tagName, text: el.textContent.trim(), href: el.getAttribute('href'), target: el.getAttribute('target'), rel: el.getAttribute('rel'),
      disabled: el.tagName === 'BUTTON' ? el.disabled : el.getAttribute('aria-disabled') === 'true', title: el.getAttribute('title') || '',
      state: el.dataset.state || '', box: { x: r.x, y: r.y, w: r.width, h: r.height },
      visible: r.width > 0 && r.height > 0 && r.bottom <= innerHeight && r.right <= innerWidth && style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) > 0.3 };
  };
  const why = group.querySelector('.io-open-why');
  const wr = why ? why.getBoundingClientRect() : null;
  return { hidden: group.hidden, rerun: one('rerun'), foxglove: one('foxglove'), why: why ? why.textContent.trim() : '',
    whyVisible: Boolean(wr && wr.width > 0 && wr.height > 0), code: why ? [...why.querySelectorAll('code')].map((c) => c.textContent) : [] };
});

async function openDx(page, base, sel) {
  await page.goto(`${base}/dx/?go=explore&sel=${encodeURIComponent(sel)}`);
  await page.waitForFunction(() => window.robotdx && window.robotdx.clock && document.querySelector('#dx-main'), null, { timeout: 30000 });
  await page.waitForFunction(() => { const g = document.querySelector('#dx-open'); return g && !g.hidden && g.querySelector('[data-open-in-item="rerun_web"]') && g.querySelector('[data-open-in-item="foxglove_web"]'); }, null, { timeout: 15000 });
  return openBar(page);
}

function flatten(node, out = []) { out.push(node); for (const child of node.children || []) flatten(child, out); return out; }

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'dx-open-'));
  const file = path.join(root, 'rerun.json');
  fs.writeFileSync(file, '{}');
  const server = await H.fixtureHost('F1', { RERUN_DISCOVERY: file });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  let timer = null;
  try {
    const { base } = server;
    const adapter = (await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(ADAPTER)}`)).node;
    const boardKey = `moteus:${adapter.identity.serial_number}/can:1`;
    timer = recorder(file, boardKey);
    await H.wait(2500);  // the host reads the doc at most every 2 s
    const context = await H.newContext(browser, 'light');
    await context.route('http://127.0.0.1:9876/**', (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<title>Rerun</title>' }));
    await context.route('https://app.foxglove.dev/**', (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<title>Foxglove</title>' }));
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);
    fs.mkdirSync(SHOTS, { recursive: true });

    // ---- the API: `foxglove` beside `rerun` -------------------------------------------------------------------------------------
    const camNode = (await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(CAMERA)}`)).node;
    check('the camera node carries foxglove {url, ws, topics} beside rerun', camNode.foxglove && camNode.foxglove.url === FOX_OPEN && camNode.foxglove.ws === WS
      && camNode.foxglove.topics.join() === '/devices/d405/color,/devices/d405/depth' && camNode.rerun && camNode.rerun.url === CAMERA_URL, camNode.foxglove);

    // ---- a listed camera: two links, new tab, measured on screen ----------------------------------------------------------------
    const cam = await openDx(page, base, CAMERA);
    check('camera: "Open in Rerun" links the recorder\'s Rerun view', cam.rerun.tag === 'A' && cam.rerun.href === CAMERA_URL && /Rerun \(web\)/.test(cam.rerun.text) && !cam.rerun.disabled, cam.rerun);
    check('camera: "Open in Foxglove" links the recorder\'s Foxglove server', cam.foxglove.tag === 'A' && cam.foxglove.href === FOX_OPEN && /Foxglove \(web\)/.test(cam.foxglove.text) && !cam.foxglove.disabled, cam.foxglove);
    check('camera: both open a new tab without the opener', [cam.rerun, cam.foxglove].every((b) => b.target === '_blank' && /\bnoopener\b/.test(b.rel || '')), [cam.rerun.rel, cam.foxglove.rel]);
    check('camera: both are visible in the viewport (getBoundingClientRect)', cam.rerun.visible && cam.foxglove.visible && cam.rerun.box.w >= 60 && cam.foxglove.box.w >= 60, [cam.rerun.box, cam.foxglove.box]);
    await page.screenshot({ path: path.join(SHOTS, 'fixture-camera.png'), clip: { x: 0, y: 0, width: 1400, height: 240 } });
    const [tab] = await Promise.all([context.waitForEvent('page', { timeout: 8000 }).catch(() => null), page.click('#dx-open [data-open-in-item="foxglove_web"]')]);
    check('a click on Open in Foxglove opens that link in a new tab', tab && tab.url() === FOX_OPEN, tab && tab.url());
    if (tab) await tab.close();

    // ---- a listed moteus board ----------------------------------------------------------------------------------------------------
    const board = await openDx(page, base, BOARD);
    check('board: Rerun and Foxglove both link', board.rerun.href === BOARD_URL && board.foxglove.href === FOX_OPEN && board.rerun.visible && board.foxglove.visible, board);
    await page.screenshot({ path: path.join(SHOTS, 'fixture-board.png'), clip: { x: 0, y: 0, width: 1400, height: 240 } });

    // ---- a device no recorder lists: shown, disabled, the reason in words beside them -----------------------------------------------
    // WHY picked from /state, not BOARD2: F1's two fdcanusbs report one serial, so BOARD2 has BOARD's key and is listed too (first run)
    const unlisted = flatten((await H.getJson(base, '/api/v1/state')).tree).filter((n) => n.rerun && n.rerun.absent === "Not in the recorder's device list");
    check('the fixture has a device the recorder does not list', unlisted.length > 0, unlisted.map((n) => n.path));
    const other = await openDx(page, base, (unlisted.find((n) => /\/can\/\d+$/.test(n.path)) || unlisted[0] || { path: BOARD2 }).path);
    check('unlisted device: both controls shown and disabled, no href', other.rerun.disabled && other.foxglove.disabled && !other.rerun.href && !other.foxglove.href, other);
    check('unlisted device: both still visible on screen', other.rerun.visible && other.foxglove.visible, [other.rerun.box, other.foxglove.box]);
    check('unlisted device: the reason is on screen in plain words', other.whyVisible && NO_RECORDER.test(other.why) && /data recorder/i.test(other.why), other.why);
    const overlap = await page.evaluate(() => { const g = document.querySelector('#dx-open').getBoundingClientRect(); const t = document.querySelector('#dx-tabs').getBoundingClientRect(); const p = document.querySelector('#dx-tree-pane').getBoundingClientRect(); return { open: g.bottom, tabs: t.top, tree: p.top }; });
    check('unlisted device: a wrapped header pushes the tabs and the tree down, never under them', overlap.open <= overlap.tabs + 0.5 && overlap.open <= overlap.tree + 0.5, overlap);
    await page.screenshot({ path: path.join(SHOTS, 'fixture-unlisted.png'), clip: { x: 0, y: 0, width: 1400, height: 240 } });

    // ---- EVERY plugged device: both controls, hrefs as the host says ----------------------------------------------------------------
    const state = await H.getJson(base, '/api/v1/state');
    const devices = flatten(state.tree).filter((n) => n.connected !== false && n.path !== 'host' && ['device', 'servo', 'node', 'part'].includes(n.kind));
    const bad = [];
    for (const n of devices) {
      const bar = await openDx(page, base, n.path);
      for (const which of ['rerun', 'foxglove']) {
        const b = bar[which], api = n[which];
        const ok = b && b.visible && (api && api.url ? (b.href === api.url && !b.disabled) : (b.disabled && !b.href && bar.whyVisible && bar.why.length > 10));
        if (!ok) bad.push({ path: n.path, which, api, b, why: bar.why });
      }
    }
    check(`every plugged device (${devices.length}) shows both, linked as /state says or disabled with a reason`, devices.length >= 3 && bad.length === 0, bad.slice(0, 4));

    // ---- the recorder stops: the open page turns both off by itself, with the start command ----------------------------------------
    await openDx(page, base, CAMERA);
    clearInterval(timer);
    timer = null;
    const stopped = await H.waitFor(async () => { const b = await openBar(page); return b && b.rerun.disabled && b.foxglove.disabled && b; }, 25000, 500);
    check('recorder gone: the open page disables both without a reload', Boolean(stopped), stopped);
    check('recorder gone: the reason says start the deployment\'s data recorder, with its command', stopped && NO_RECORDER.test(stopped.why) && /start/i.test(stopped.why) && stopped.code.includes(START_CMD), stopped && [stopped.why, stopped.code]);
    check('recorder gone: both still visible', stopped && stopped.rerun.visible && stopped.foxglove.visible, stopped && [stopped.rerun.box, stopped.foxglove.box]);
    await page.screenshot({ path: path.join(SHOTS, 'fixture-camera-no-recorder.png'), clip: { x: 0, y: 0, width: 1400, height: 240 } });

    const pageErrors = watch.errors.filter((text) => !/^4\d\d /.test(text));
    check('no page error', pageErrors.length === 0, pageErrors);
  } catch (error) {
    check('the run finished', false, String(error && error.stack || error));
  } finally {
    if (timer) clearInterval(timer);
    await browser.close();
    H.stopServer(server.child);
  }
  process.exit(H.summary());
})();
