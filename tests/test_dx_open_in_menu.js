#!/usr/bin/env node
// "Open in ▾" (web/open-in.js, docs/peps/0026) in the REAL pages, headless Chrome, on the fixture host F1 with a fixture discovery doc
// (what the always-on data recorder writes) and STUB local apps: IO_DIAGNOSTICS_FOXGLOVE_BIN and IO_DIAGNOSTICS_RERUN_BIN point at a
// script that appends its argv to a file, so the host's spawn is proved without opening Foxglove or Rerun on anyone's screen.
//
// Zach, 2026-12-12: "a open in rerun button easily avaliable on each page ... rerun (local), foxglove (web) foxglove (local) ...
// default can be like foxglove local if its support". Every claim is measured (getBoundingClientRect, the stub's argv), never "exists".
//
//   OPEN_IN_SHOTS=<dir> /usr/bin/node /home/bam/bam_ws/src/core/io-monitor/tests/test_dx_open_in_menu.js
'use strict';

const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check, fs, os, path, BOARD, CAMERA, ADAPTER } = H;

const CAMERA_KEY = 'usb:8086:0b5b:219323070276';   // the fixture RealSense: its identity serial (test_rerun_link_page.js)
const GRPC = 'rerun+http://127.0.0.1:9877/proxy';
const CAMERA_URL = `http://127.0.0.1:9876/?url=${encodeURIComponent(GRPC)}`;   // the cell recorder's form: the web viewer on its gRPC
const BOARD_URL = 'http://127.0.0.1:9876/?entity=can_1';
const WS = 'ws://127.0.0.1:8765';
const FOX_OPEN = 'https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=ws%3A%2F%2F127.0.0.1%3A8765';
const FOX_URI = 'foxglove://open?ds=foxglove-websocket&ds.url=ws%3A%2F%2F127.0.0.1%3A8765';
const SHOTS = process.env.OPEN_IN_SHOTS || path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'open-in-shots-')));
const TABS = ['overview', 'diagnostics', 'state', 'config', 'log', 'utilities'];

function recorder(file, boardKey) {
  const write = () => fs.writeFileSync(file, JSON.stringify({
    schema: 'rerun-discovery/1', updated: Date.now() / 1000, viewer_url: 'http://127.0.0.1:9876', cell_url: 'http://127.0.0.1:9876/?entity=cell',
    start_cmd: 'data-recorder run --config rigs/bam_arm.toml',
    foxglove: { url: WS, port: 8765, requested_port: 8765, open: FOX_OPEN, channels: ['/devices/d405/color', '/devices/can_1', '/events'] },
    devices: [
      { key: CAMERA_KEY, label: 'RealSense D405', entity_root: '/devices/d405', url: CAMERA_URL, live: true, last_t: Date.now() / 1000 },
      { key: boardKey, label: 'CAN 1', entity_root: '/devices/can_1', url: BOARD_URL, live: false, last_t: Date.now() / 1000 - 60 },
    ] }));
  write();
  return setInterval(write, 1000);
}
function stub(file, log) {
  fs.writeFileSync(file, `#!/usr/bin/python3\nimport json, sys\nopen(${JSON.stringify(log)}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n`);
  fs.chmodSync(file, 0o755);
  return file;
}
const lines = (log) => (fs.existsSync(log) ? fs.readFileSync(log, 'utf8').trim().split('\n').filter(Boolean).map((l) => JSON.parse(l)) : []);

// the control as drawn, in the given scope: main button, caret, the menu (open or not) and each row; boxes measured
const control = (page, scope) => page.evaluate((sel) => {
  const root = document.querySelector(sel);
  const el = root && root.querySelector('[data-open-in]');
  if (!el) return null;
  const box = (e) => { if (!e) return null; const r = e.getBoundingClientRect(); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), right: Math.round(r.right), bottom: Math.round(r.bottom) }; };
  const onScreen = (e) => { const r = e && e.getBoundingClientRect(); return Boolean(r && r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight); };
  const main = el.querySelector('[data-open-in-run]');
  const caret = el.querySelector('[data-open-in-caret]');
  const menu = el.querySelector('[role="menu"]');
  const rows = [...el.querySelectorAll('[role="menuitem"]')].map((r) => ({ id: r.dataset.openInItem, tag: r.tagName, disabled: r.getAttribute('aria-disabled') === 'true',
    text: r.textContent.replace(/\s+/g, ' ').trim(), href: r.getAttribute('href'), onScreen: onScreen(r) }));
  const why = el.querySelector('.io-open-why');
  const status = el.querySelector('.io-open-status');
  // the topmost element at the menu's centre is the menu (nothing paints over it)
  let onTop = false;
  if (menu && !menu.hidden) { const r = menu.getBoundingClientRect(); const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); onTop = Boolean(hit && menu.contains(hit)); }
  return { main: main && { id: main.dataset.openInRun, tag: main.tagName, text: main.textContent.trim(), disabled: Boolean(main.disabled), href: main.getAttribute('href'),
    live: Boolean(main.querySelector('.io-open-dot.on')), onScreen: onScreen(main), box: box(main) },
    caret: caret && { expanded: caret.getAttribute('aria-expanded'), onScreen: onScreen(caret) },
    menuOpen: Boolean(menu && !menu.hidden), menuOnScreen: Boolean(menu && !menu.hidden && onScreen(menu)), menuBox: box(menu), menuOnTop: onTop, rows,
    why: why ? why.textContent.trim() : '', whyOnScreen: onScreen(why), status: status ? status.textContent.trim() : '' };
}, scope);

async function openDx(page, base, sel, tab) {
  await page.goto(`${base}/dx/?go=explore&sel=${encodeURIComponent(sel)}${tab ? `&page=${tab}` : ''}`);
  await page.waitForFunction(() => window.robotdx && document.querySelector('#dx-main'), null, { timeout: 30000 });
  await page.waitForFunction(() => { const g = document.querySelector('#dx-open'); return g && !g.hidden && g.querySelector('[data-open-in-run]'); }, null, { timeout: 15000 });
  await page.waitForFunction(() => window.IOOpenIn && window.IOOpenIn.internals.apps, null, { timeout: 10000 });
  await page.waitForTimeout(300);
  return control(page, '#dx-open');
}
const clearPick = (page) => page.evaluate(() => { try { localStorage.removeItem('robotdx.open-in.pick'); } catch (_) { /* */ } });

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'open-in-'));
  const file = path.join(root, 'rerun.json');
  fs.writeFileSync(file, '{}');
  const foxLog = path.join(root, 'foxglove-argv.jsonl');
  const rerunLog = path.join(root, 'rerun-argv.jsonl');
  const env = { RERUN_DISCOVERY: file, IO_DIAGNOSTICS_FOXGLOVE_BIN: stub(path.join(root, 'foxglove-studio'), foxLog),
    IO_DIAGNOSTICS_RERUN_BIN: stub(path.join(root, 'rerun'), rerunLog), IO_DIAGNOSTICS_RERUN_OPEN: 'native' };
  const server = await H.fixtureHost('F1', env);
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  let timer = null;
  try {
    const { base } = server;
    fs.mkdirSync(SHOTS, { recursive: true });
    const adapter = (await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(ADAPTER)}`)).node;
    timer = recorder(file, `moteus:${adapter.identity.serial_number}/can:1`);
    await H.wait(2500);  // the host reads the doc at most every 2 s
    const context = await H.newContext(browser, 'light');
    await context.route('http://127.0.0.1:9876/**', (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<title>Rerun</title>' }));
    await context.route('https://app.foxglove.dev/**', (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<title>Foxglove</title>' }));
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);

    // ---- the host's installed apps ------------------------------------------------------------------------------------------------
    const apps = await H.getJson(base, '/api/v1/viewers');
    check('GET /api/v1/viewers: both stub apps available', apps.foxglove_local.available && apps.rerun_local.available, apps);

    // ---- closed: one split button, Foxglove (local) by default --------------------------------------------------------------------
    let cam = await openDx(page, base, CAMERA);
    check('camera: the main button says "Open in Foxglove (local)"', cam.main.id === 'foxglove_local' && /Open in Foxglove \(local\)/.test(cam.main.text) && !cam.main.disabled, cam.main);
    check('camera: live dot on, button + caret on screen', cam.main.live && cam.main.onScreen && cam.caret.onScreen && cam.caret.expanded === 'false', [cam.main, cam.caret]);
    check('camera: menu closed until asked', !cam.menuOpen, cam.menuOpen);
    check('the old two links are gone', await page.evaluate(() => !document.querySelector('[data-dx-open]')), null);
    await page.screenshot({ path: path.join(SHOTS, 'dx-closed.png'), clip: { x: 0, y: 0, width: 1400, height: 200 } });

    // ---- open: four rows, all supported, on screen, on top ---------------------------------------------------------------------------
    await page.click('#dx-open [data-open-in-caret]');
    cam = await control(page, '#dx-open');
    check('caret opens the menu (aria-expanded true)', cam.menuOpen && cam.caret.expanded === 'true', cam.caret);
    check('four rows in order', cam.rows.map((r) => r.id).join() === 'foxglove_local,foxglove_web,rerun_local,rerun_web', cam.rows.map((r) => r.id));
    check('all four enabled on the streamed camera', cam.rows.every((r) => !r.disabled), cam.rows);
    check('the menu is inside the viewport (getBoundingClientRect)', cam.menuOnScreen && cam.rows.every((r) => r.onScreen), cam.menuBox);
    check('nothing paints over the menu', cam.menuOnTop, cam.menuBox);
    check('web rows link the recorder\'s URLs', cam.rows[1].href === FOX_OPEN && cam.rows[3].href === CAMERA_URL, [cam.rows[1].href, cam.rows[3].href]);
    await page.screenshot({ path: path.join(SHOTS, 'dx-menu-open.png'), clip: { x: 0, y: 0, width: 1400, height: 420 } });

    // ---- Foxglove (local): the host spawns the app on the row's server ------------------------------------------------------------
    await page.click('#dx-open [data-open-in-item="foxglove_local"]');
    const fox = await H.waitFor(() => lines(foxLog).length >= 1 && lines(foxLog), 10000);
    check('Foxglove (local): the stub ran with the deep link to the recorder\'s server', fox && JSON.stringify(fox[0]) === JSON.stringify([FOX_URI]), fox);
    const after = await H.waitFor(async () => { const c = await control(page, '#dx-open'); return /Opened in Foxglove \(local\)/.test(c.status) && c; }, 8000);
    check('Foxglove (local): the bar says it opened; the menu closed', after && !after.menuOpen, after && after.status);

    // ---- Rerun (local) through the main button once picked; the pick is remembered across a reload ---------------------------------
    await page.click('#dx-open [data-open-in-caret]');
    await page.click('#dx-open [data-open-in-item="rerun_local"]');
    const rr = await H.waitFor(() => lines(rerunLog).length >= 1 && lines(rerunLog), 10000);
    check('Rerun (local): the stub viewer ran as rerun --connect <the row\'s gRPC>', rr && JSON.stringify(rr[0]) === JSON.stringify(['--connect', GRPC]), rr);
    cam = await openDx(page, base, CAMERA);
    check('after a reload the main button is the remembered Rerun (local)', cam.main.id === 'rerun_local' && /Open in Rerun \(local\)/.test(cam.main.text), cam.main);
    await page.click('#dx-open [data-open-in-run]');
    const rr2 = await H.waitFor(() => lines(rerunLog).length >= 2 && lines(rerunLog), 10000);
    check('the main button runs the remembered pick', rr2 && rr2.length === 2, rr2);
    await page.screenshot({ path: path.join(SHOTS, 'dx-remembered-rerun-local.png'), clip: { x: 0, y: 0, width: 1400, height: 200 } });

    // ---- a web pick opens a new tab ---------------------------------------------------------------------------------------------------
    await page.click('#dx-open [data-open-in-caret]');
    const [tab] = await Promise.all([context.waitForEvent('page', { timeout: 8000 }).catch(() => null), page.click('#dx-open [data-open-in-item="foxglove_web"]')]);
    check('Foxglove (web) opens app.foxglove.dev on the server in a new tab', tab && tab.url() === FOX_OPEN, tab && tab.url());
    if (tab) await tab.close();
    cam = await control(page, '#dx-open');
    check('…and becomes the main button (a link)', cam.main.id === 'foxglove_web' && cam.main.tag === 'A' && cam.main.href === FOX_OPEN, cam.main);
    await clearPick(page);

    // ---- every tab of the entity page carries the control ----------------------------------------------------------------------------
    const tabs = [];
    for (const t of TABS) {
      const c = await openDx(page, base, CAMERA, t);
      tabs.push({ t, ok: Boolean(c && c.main && c.main.onScreen && c.caret.onScreen && c.main.id === 'foxglove_local'), box: c && c.main && c.main.box });
    }
    check(`the control is on screen on every tab (${TABS.join(', ')})`, tabs.every((x) => x.ok), tabs);

    // ---- a moteus board with only Rerun's web URL (no gRPC): Rerun (local) off with why, Foxglove on --------------------------------
    const board = await openDx(page, base, BOARD);
    await page.click('#dx-open [data-open-in-caret]');
    const boardOpen = await control(page, '#dx-open');
    const rLocal = boardOpen.rows.find((r) => r.id === 'rerun_local');
    check('board: Rerun (local) disabled, saying the recorder names no gRPC address', rLocal.disabled && /gRPC/.test(rLocal.text), rLocal);
    check('board: default still Foxglove (local)', board.main.id === 'foxglove_local', board.main);
    await page.screenshot({ path: path.join(SHOTS, 'dx-board-menu.png'), clip: { x: 0, y: 0, width: 1400, height: 420 } });
    await page.keyboard.press('Escape');
    check('Escape closes the menu', !(await control(page, '#dx-open')).menuOpen, null);

    // ---- a device nothing streams: still drawn, everything disabled with reasons -----------------------------------------------------
    const flatten = (n, out = []) => { out.push(n); for (const c of n.children || []) flatten(c, out); return out; };
    const unlisted = flatten((await H.getJson(base, '/api/v1/state')).tree).find((n) => n.rerun && n.rerun.absent && n.path !== 'host');
    const none = await openDx(page, base, unlisted.path);
    check('unlisted device: the main button is drawn, disabled, on screen', none.main.disabled && none.main.onScreen, none.main);
    check('unlisted device: the reason is on the bar in words', none.whyOnScreen && /recorder/i.test(none.why) && none.why.length > 20, none.why);
    await page.click('#dx-open [data-open-in-caret]');
    const noneOpen = await control(page, '#dx-open');
    check('unlisted device: the menu still opens with four disabled rows', noneOpen.menuOpen && noneOpen.rows.length === 4 && noneOpen.rows.every((r) => r.disabled), noneOpen.rows);
    await page.screenshot({ path: path.join(SHOTS, 'dx-unlisted-menu.png'), clip: { x: 0, y: 0, width: 1400, height: 420 } });

    // ---- the classic page's header carries the same control ----------------------------------------------------------------------------
    await page.goto(`${base}/?sel=${encodeURIComponent(CAMERA)}`);
    await H.ready(page);
    await page.waitForFunction(() => document.querySelector('.d6-head [data-open-in] [data-open-in-run]') && window.IOOpenIn.internals.apps, null, { timeout: 15000 });
    await page.waitForTimeout(300);
    const classic = await control(page, '.d6-head');
    check('classic header: "Open in Foxglove (local)" on screen', classic && classic.main.id === 'foxglove_local' && classic.main.onScreen, classic && classic.main);
    await page.click('.d6-head [data-open-in-caret]');
    await page.waitForTimeout(1500);  // the header redraws on its own tick: the menu must survive it
    const classicOpen = await control(page, '.d6-head');
    check('classic header: the menu opens, survives a redraw, sits on screen and on top', classicOpen.menuOpen && classicOpen.menuOnScreen && classicOpen.menuOnTop && classicOpen.rows.length === 4, classicOpen.menuBox);
    await page.screenshot({ path: path.join(SHOTS, 'classic-menu-open.png'), clip: { x: 0, y: 0, width: 1400, height: 480 } });

    const pageErrors = watch.errors.filter((text) => !/^4\d\d /.test(text));
    check('no page error', pageErrors.length === 0, pageErrors);
  } catch (error) {
    check('the run finished', false, String(error && error.stack || error));
  } finally {
    if (timer) clearInterval(timer);
    await browser.close();
    H.stopServer(server.child);
  }
  console.log(`shots: ${SHOTS}`);
  process.exit(H.summary());
})();
