// The cell's sorting belt in the real page (lane three-parts, 2026-12-10; driver_moteus 055e17c, hardware off), on fixture F1 +
// tests/fixtures/plugins-conveyor (driver_moteus' plugin with --conveyor 51, replayed from its fake bus):
//   - CAN 51's board is a row, and the conveyor a part row via it;
//   - the conveyor's tabs are the CONVEYOR page's sections: State (Belt and Drive plots, Now), Command (the generated ServoCommand
//     form, marked "moves", read-only), Settings (max speed, acceleration);
//   - key elements are MEASURED (visible, non-zero, inside the viewport, not covered), not just present.
//
//   node tests/test_conveyor_part_pages.js
// IO_DIAG_PORT=<port> serves on that port; IO_DIAG_SHOTS=<dir> saves the screenshots and measured.json there. Nothing opens a port.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const PLUGINS = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-conveyor');
const BOARD = `${H.ADAPTER}/can/51`;
const BELT = `${BOARD}/conveyor`;
const SHOTS = process.env.IO_DIAG_SHOTS || '';
const MEASURED = [];

async function measure(page, selector, what) {
  const box = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    el.scrollIntoView({ block: 'nearest' });
    const r = el.getBoundingClientRect();
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    const style = getComputedStyle(el);
    return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height), vw: innerWidth, vh: innerHeight,
      visible: style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) > 0, onTop: Boolean(top && (top === el || el.contains(top))) };
  }, selector);
  const ok = Boolean(box && box.visible && box.w > 0 && box.h > 0 && box.x >= 0 && box.y >= 0 && box.x + box.w <= box.vw && box.y + box.h <= box.vh && box.onTop);
  MEASURED.push({ what, selector, ...(box || {}), ok });
  check(`measured: ${what}`, ok, JSON.stringify(box));
  return box;
}

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'conveyor-part-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: PLUGINS, args: process.env.IO_DIAG_PORT ? ['--port', process.env.IO_DIAG_PORT] : [] });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  // WHY d6 pinned (docs/peps/0023): this suite measures d6's own State / Configuration (contract blocks, flat rows, the Edit… form);
  // the default is d7 now (tests/test_state_config_splice.js), and d6 stays a pick in the Prototype picker. No assertion changed.
  require('./pin_layout').pinDetailLayout(browser, 'd6');
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  try {
    const { base } = server;
    console.log(`serving ${base}`);
    const node = (p) => H.getJson(base, `/api/v1/node?path=${encodeURIComponent(p)}`).catch(() => ({}));
    const ready = await H.waitFor(async () => (await node(BELT)).contract_page, 90000, 500);
    check('the replayed plugin reports the belt on its conveyor page', Boolean(ready));
    await H.wait(6000); // a second diagnose: the plots have two points
    const api = await node(BELT);
    check('the conveyor is a part via CAN 51', (api.entity || {}).kind === 'part' && (api.entity || {}).via === BOARD, JSON.stringify(api.entity || {}).slice(0, 200));

    const context = await H.newContext(browser, 'light');
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);
    await H.open(page, base, BELT);
    await page.waitForTimeout(800);
    const label = await page.$eval(`[data-t6-path="${BELT}"]`, (el) => el.innerText.trim().split('\n')[0]).catch(() => '');
    check('the tree draws the conveyor row', /conveyor/i.test(label), label);
    await measure(page, `[data-t6-path="${BELT}"]`, 'tree row: conveyor (CAN 51)');
    const tabs = await page.$$eval('[data-d6-tab]', (els) => els.map((el) => el.dataset.d6Tab));
    check('the same five tabs as every part (docs/peps/0017)', tabs.join() === 'diagnostics,state,config,log,utilities', JSON.stringify(tabs));
    const blocks = () => page.$$eval('.d6-panel .d6-blk-h', (els) => els.map((el) => el.textContent.trim()));

    await H.goTab(page, 'state');
    await page.waitForTimeout(1500);
    const plots = await page.$$eval('.d6-panel [data-cp-kind="plot"] .cp-head, .d6-panel [data-cp-kind="plot"] h3, .d6-panel [data-cp-kind="plot"]', (els) => els.map((el) => el.innerText.trim().split('\n')[0]));
    check('State: the Belt and Drive plots', plots.some((t) => /Belt/.test(t)) && plots.some((t) => /Drive/.test(t)), JSON.stringify(plots.slice(0, 6)));
    await measure(page, '.d6-panel [data-cp-kind="plot"] svg', 'State: Belt plot');
    const now = await page.textContent('.d6-panel [data-cp-kind="values"]').catch(() => '');
    check('State: Now shows the belt speed in m/s', /m\/s/.test(now), now.trim().slice(0, 200));
    await measure(page, '.d6-panel [data-cp-kind="values"]', 'State: Now values');
    await shot(page, 'conveyor-state.png');

    await H.goTab(page, 'utilities');
    await page.waitForTimeout(600);
    check('Utilities: an "Open Command Panel" launcher, the command form not inline', Boolean(await page.$('[data-d6-launcher="command"]')) && !(await page.$('.d6-panel [data-cp-kind="command_form"]')));
    const panel = await H.openCommandPanel(page);
    const command = await panel.textContent('[data-cp-kind="command_form"]').catch(() => '');
    check('Command: the ServoCommand form, marked as moving hardware, read-only', /makes hardware move/.test(command) && /never from this page/.test(command), command.trim().slice(0, 200));
    await measure(panel, '[data-cp-kind="command_form"]', 'Command: command form');
    await shot(panel, 'conveyor-command.png');
    await panel.close();

    await H.goTab(page, 'config');
    await page.waitForTimeout(600);
    check('Configuration: the contract\'s Settings section is a headed block', (await blocks()).includes('Settings'), JSON.stringify(await blocks()));
    const fields = await page.$$eval('.d6-panel [data-cp-kind="settings_form"] .cp-frow span:first-child', (els) => els.map((el) => el.innerText.trim()));
    check('Settings: max speed and acceleration', fields.some((f) => /max.?speed/i.test(f)) && fields.some((f) => /acceleration/i.test(f)), JSON.stringify(fields));
    await measure(page, '.d6-panel [data-cp-kind="settings_form"]', 'Settings: settings form');
    await shot(page, 'conveyor-settings.png');

    await H.open(page, base, BOARD);
    await page.waitForTimeout(600);
    await measure(page, `[data-t6-path="${BOARD}"]`, 'tree row: CAN 51 board');
    await shot(page, 'conveyor-board-can51.png');

    check('no console errors or failed requests', watch.errors.length === 0, watch.errors.join(' | '));
    if (SHOTS) fs.writeFileSync(path.join(SHOTS, 'measured.json'), JSON.stringify(MEASURED, null, 1));
    await context.close();
  } catch (error) {
    check('the run finished without throwing', false, error.stack || String(error));
  } finally {
    await browser.close();
    H.stopServer(server.child);
  }
  process.exitCode = H.summary();
})();
