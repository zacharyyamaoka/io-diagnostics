#!/usr/bin/env node
// "Open in Rerun" / "Open in Foxglove" on a component's row of the RobotDx page (web/dx/) link to THAT component's view in its own
// like_keras deployment's data recorder (like_keras A87, io_diagnostics/component_viewers.py), measured in the REAL page on the
// fixture host F1 in headless Chrome. Run by tools/prove_component_viewers.sh, which starts the device-free deployment
// (tests/fixtures/plugins-component/recorded_owner.py, `lk run ... --record rerun,foxglove`) under F1's fdcanusb name and hands
// over what its datasheet says (read with like_keras' own `lk ls` / attach.request, not through RobotDx: the oracle):
//
//   CV_RUNTIME=<XDG_RUNTIME_DIR of the deployment>  CV_EXPECT=<json: web, ws, layouts{}>  CV_OUT=<shots dir>  node this
//
// Every claim is measured (href, text, getBoundingClientRect), never "the element exists".
'use strict';

const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check, fs, path, ADAPTER, BOARD } = H;

const EXPECT = JSON.parse(fs.readFileSync(process.env.CV_EXPECT, 'utf8'));
const OUT = process.env.CV_OUT;
const FOX = (ws) => `https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=${encodeURIComponent(ws)}`;

const bar = (page) => page.evaluate(() => {
  const group = document.querySelector('#dx-open');
  // the "Open in ▾" menu (docs/peps/0026): Rerun / Foxglove are its web rows, read with the menu open
  const caret = group && group.querySelector('[data-open-in-caret]');
  if (caret && caret.getAttribute('aria-expanded') !== 'true') caret.click();
  const one = (which) => {
    const el = group && group.querySelector(`[data-open-in-item="${which}_web"]`);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { tag: el.tagName, href: el.getAttribute('href'), tab: el.dataset.tab || '', layout: el.dataset.layout || '', title: el.title,
      visible: r.width > 0 && r.height > 0 && r.bottom <= innerHeight && r.right <= innerWidth };
  };
  const note = group && [...group.querySelectorAll('[data-open-in-item$="_web"] .io-open-row-hint')].find((n) => /layout/.test(n.textContent));
  const nr = note ? note.getBoundingClientRect() : null;
  return { rerun: one('rerun'), foxglove: one('foxglove'), note: note ? note.textContent.trim() : '',
    noteVisible: Boolean(nr && nr.width > 0 && nr.height > 0), why: ((group && group.querySelector('.io-open-why')) || {}).textContent || '' };
});

async function openDx(page, base, sel) {
  await page.goto(`${base}/dx/?go=explore&sel=${encodeURIComponent(sel)}`);
  await page.waitForFunction(() => window.robotdx && document.querySelector('#dx-main'), null, { timeout: 30000 });
  await page.waitForFunction(() => { const a = document.querySelector('#dx-open [data-open-in-item="rerun_web"]'); return a && a.tagName === 'A'; }, null, { timeout: 20000 });
  await page.waitForTimeout(400);
  return bar(page);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await H.fixtureHost('F1', { XDG_RUNTIME_DIR: process.env.CV_RUNTIME });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  try {
    const { base } = server;
    const page = await (await H.newContext(browser)).newPage();
    for (const [row, component, shot] of [[ADAPTER, 'self', 'robotdx-adapter'], [BOARD, 'can1', 'robotdx-can1']]) {
      const node = (await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(row)}`)).node;
      check(`${component}: /node's rerun is its deployment's web viewer`, node.rerun && node.rerun.url === EXPECT.web, node.rerun);
      check(`${component}: /node names its own component and tab`, node.rerun && node.rerun.component === component
        && String(node.rerun.tab).startsWith(`${component} (`), node.rerun);
      check(`${component}: /node's foxglove is its deployment's server, its own layout`, node.foxglove && node.foxglove.ws === EXPECT.ws
        && node.foxglove.layout === EXPECT.layouts[component], node.foxglove);
      const seen = await openDx(page, base, row);
      check(`${component}: the Rerun button links the recorder's web viewer`, seen.rerun && seen.rerun.tag === 'A' && seen.rerun.href === EXPECT.web
        && seen.rerun.visible, seen.rerun);
      check(`${component}: the Rerun button carries its tab`, seen.rerun && seen.rerun.tab.startsWith(`${component} (`), seen.rerun);
      check(`${component}: the Foxglove button links app.foxglove.dev on the recorder's ws`, seen.foxglove && seen.foxglove.tag === 'A'
        && seen.foxglove.href === FOX(EXPECT.ws) && seen.foxglove.visible, seen.foxglove);
      check(`${component}: the layout to import is on screen`, seen.noteVisible && seen.note.includes(EXPECT.layouts[component]), seen.note);
      check(`${component}: no "no recorder" reason`, !seen.why, seen.why);
      await page.screenshot({ path: path.join(OUT, `${shot}.png`) });
      await page.locator('#dx-open').screenshot({ path: path.join(OUT, `${shot}-buttons.png`) });
    }
  } finally {
    await browser.close();
    H.stopServer(server.child);
  }
  process.exit(H.summary());
})().catch((error) => { console.error(error); process.exit(1); });
