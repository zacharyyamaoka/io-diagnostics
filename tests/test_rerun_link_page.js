// "Open in Rerun" on the real entity page, over a fixture host: every device row's header has the button (owner-buttons.js), which
// POSTs /api/v1/deployments/rerun {path}; the host starts the device's deployment and its view on demand (rerun_open.py). Zach,
// 2026-12-11: "we should have basically that option to be like, open this driver or whatever it is within rerun ... that should show
// like the standard viewer basically for it". The recorder's discovery doc (rerun_links.py) still gives the palette its cell view.
// The deployments API is answered by the test (route), so nothing is started: tests/test_rerun_open.py covers the host side and
// tests/test_open_in_rerun_hardware.py the real devices.
//
//   node tests/test_rerun_link_page.js        (a fixture host on a scratch port, RERUN_DISCOVERY in its env; no hardware, never :8820-8822)
'use strict';

const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check, fs, os, path } = H;

const CAMERA_KEY = 'usb:8086:0b5b:219323070276';   // the fixture RealSense: its identity serial
const CAMERA_URL = 'http://127.0.0.1:9876/?entity=d405';
const CELL_URL = 'http://127.0.0.1:9876/?entity=cell';
const START_CMD = 'data-recorder serve --cell rack';
const SHOT = path.join(H.ROOT, 'reports', 'media', 'open-in-rerun-2026-12-11', 'page-button.png');

// the recorder rewrites its doc every second; a test that wrote it once would watch it go stale after 10 s
function recorder(file) {
  const write = () => fs.writeFileSync(file, JSON.stringify({
    schema: 'rerun-discovery/1', updated: Date.now() / 1000, viewer_url: 'http://127.0.0.1:9876', cell_url: CELL_URL, start_cmd: START_CMD,
    devices: [{ key: CAMERA_KEY, label: 'RealSense D405', entity_root: '/cell/d405', url: CAMERA_URL, live: true, last_t: Date.now() / 1000 }] }));
  write();
  return setInterval(write, 1000);
}

const buttonOf = (page) => page.evaluate(() => {
  const el = [...document.querySelectorAll('.d6-line [data-owner-verb="rerun"]')][0];
  return el ? { text: el.textContent.trim(), disabled: el.disabled, title: el.title, box: el.getBoundingClientRect().toJSON(),
    oldLink: Boolean(document.querySelector('.d6-line [data-d6-rerun]')) } : null;
});

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rerun-link-'));
  const file = path.join(root, 'rerun.json');
  let timer = recorder(file);
  const server = await H.fixtureHost('F1', { RERUN_DISCOVERY: file });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  try {
    const { base } = server;
    const context = await H.newContext(browser, 'light');
    await context.route('http://127.0.0.1:9876/**', (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<title>Rerun</title>' }));
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);

    // the deployments API, answered here: the device is running; Open in Rerun says it opened the native viewer
    const posted = [];
    await context.route('**/api/v1/deployments**', async (route) => {
      const request = route.request();
      if (request.method() === 'POST') {
        const body = JSON.parse(request.postData() || '{}');
        posted.push([new URL(request.url()).pathname, body]);
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ state: 'opened', opened: 'native', path: body.path,
          grpc_url: 'rerun+http://127.0.0.1:9931/proxy', web_url: 'http://127.0.0.1:9932/?url=rerun%2Bhttp%3A%2F%2F127.0.0.1%3A9931%2Fproxy' }) });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ device: 'usb:8086:0b5b:219323070276', state: 'running',
        address: 'unix:/run/user/1000/like_keras/x.sock', pid: 7, exit: 0, attached: true }) });
    });

    // ---- the API: the host still marks what can be viewed (the palette reads it) ----------------------------------------------------
    const node = (await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(H.CAMERA)}`)).node;
    check('the camera node is marked viewable (rerun)', Boolean(node.rerun), node.rerun);
    const state = await H.getJson(base, '/api/v1/state');
    check('the state tree carries the cell link (host)', state.tree.rerun && state.tree.rerun.url === CELL_URL, state.tree.rerun);

    // ---- the camera's header: the button, a press posts the row, the note says where it opened ------------------------------------
    await H.open(page, base, H.CAMERA, 'diagnostics');
    await page.waitForSelector('.d6-line [data-owner-verb="rerun"]', { timeout: 10000 });
    const button = await buttonOf(page);
    check('the camera header has an enabled "Open in Rerun" button, and no recorder link beside it', button && button.text === 'Open in Rerun' && !button.disabled && !button.oldLink, button);
    await page.click('.d6-line [data-owner-verb="rerun"]');
    // WHY wait for the answer's words: the note first says "Opening Rerun…" while the host starts the view
    await page.waitForFunction(() => /Opened in Rerun/.test((document.querySelector('.d6-line [data-owner-note]') || {}).textContent || ''), null, { timeout: 8000 }).catch(() => null);
    check('the press posts the camera\'s row', posted.length === 1 && posted[0][0] === '/api/v1/deployments/rerun' && posted[0][1].path === H.CAMERA, posted);
    const note = await page.evaluate(() => { const el = document.querySelector('.d6-line [data-owner-note]'); const a = el && el.querySelector('a'); return el && { text: el.textContent, href: a && a.href }; });
    check('it says "Opened in Rerun" with the web view one click away', note && /Opened in Rerun/.test(note.text) && /:9932\//.test(note.href || ''), note);
    fs.mkdirSync(path.dirname(SHOT), { recursive: true });
    await page.screenshot({ path: SHOT, clip: { x: 0, y: 0, width: 1400, height: 260 } });
    console.log(`screenshot: ${SHOT}`);

    // ---- a board: the same button, its own row (the host focuses the view on that board) ----------------------------------------
    await H.open(page, base, H.BOARD, 'diagnostics');
    await page.waitForSelector('.d6-line [data-owner-verb="rerun"]', { timeout: 10000 });
    await page.click('.d6-line [data-owner-verb="rerun"]');
    await H.waitFor(async () => posted.length === 2, 8000, 100);
    check('a board\'s press posts the board\'s own row', posted[1] && posted[1][1].path === H.BOARD, posted);

    // ---- the palette: Ctrl+K, Ctrl+P and Ctrl+O all open it; "rerun" and "open" bring up the Rerun commands ------------------------
    // Zach, 2026-11-13: "bind ctrl P ctrl K and ctrl O to open the search/command ... if I search for rerun or open etc than I want
    // to see thoose commands come up"
    const palOpen = () => page.evaluate(() => { const b = document.querySelector('.lx-pal-back'); return Boolean(b && !b.hidden); });
    const palRows = () => page.evaluate(() => [...document.querySelectorAll('.lx-pal-i')].map((el) => el.querySelector('.lab').textContent));
    const palSubs = () => page.evaluate(() => [...document.querySelectorAll('.lx-pal-i')].map((el) => `${el.querySelector('.lab').textContent} | ${el.querySelector('.sub').textContent}`));
    for (const key of ['k', 'p', 'o']) {
      await page.keyboard.press(`Control+${key}`);
      await page.waitForTimeout(150);
      const opened = await palOpen();
      await page.keyboard.press('Escape');
      await page.waitForTimeout(100);
      check(`Ctrl+${key.toUpperCase()} opens the palette`, opened && !(await palOpen()), opened);
    }
    await H.goTo(page, 'host');
    await page.keyboard.press('Control+p');
    await page.keyboard.type('rerun');
    await page.waitForTimeout(150);
    const rerunRows = await palRows();
    check('typing "rerun" lists the cell and the devices in Rerun, each row telling its device apart (the fixture has two D405s)', rerunRows.includes('Open the cell in Rerun') && rerunRows.some((t) => /^Open .*D405.* in Rerun$/.test(t))
      && new Set(await palSubs()).size === rerunRows.length, await palSubs());
    await page.fill('.lx-pal-in input', 'open');
    await page.waitForTimeout(150);
    const openRows = await palRows();
    check('typing "open" lists them too', openRows.includes('Open the cell in Rerun') && openRows.some((t) => /D405.* in Rerun$/.test(t)), openRows);
    await page.fill('.lx-pal-in input', 'rerun d405');
    await page.waitForTimeout(150);
    const before = posted.length;
    await page.keyboard.press('Enter');
    await H.waitFor(async () => posted.length > before, 8000, 100);
    check('Enter on a device opens its view the same way (POST /rerun with its row)', posted.length > before && posted[posted.length - 1][0] === '/api/v1/deployments/rerun' && /usb-6/.test(posted[posted.length - 1][1].path || ''), posted);
    await page.keyboard.press('Control+p');
    await page.keyboard.type('rerun cell');
    await page.waitForTimeout(150);
    const [tab] = await Promise.all([context.waitForEvent('page', { timeout: 8000 }).catch(() => null), page.keyboard.press('Enter')]);
    check('the cell entry still opens the recorder\'s cell view in a new tab', tab && tab.url() === CELL_URL, tab && tab.url());
    if (tab) await tab.close();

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
