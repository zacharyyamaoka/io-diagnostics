// The five-bar arm's moteus boards in the real page (lane moteus-parts, then lane fivebar-wire, 2026-12-10), on fixture F1 +
// tests/fixtures/plugins-fivebar (driver_moteus' plugin replayed with the REAL bam_fb_v2 hardware folder, pinned at bam_dev_pkgs
// 20202ff94; the Command console on driver_moteus' firmware twin):
//   - every board is its own row with its robotparts id: CAN 11-13 mjbots-moteus-r4-11, CAN 14-17 mjbots-moteus-c1;
//   - every board's motor is its own row via the board, NAMED as its part ("JMC 60ASM400-5-1024C motor", "SteadyWin GIM4305-10
//     motor"), its robotparts id kept (jmc-60asm400-5-1024c, steadywin-gim4305-10), each saying it comes from the folder bam_fb_v2;
//   - each board's joint is the folder's (j1 j2 c1 w1 w2 w3 claw); a c1's State tab draws the servo page and links its joint (w1);
//   - its Settings tab draws the settings form WITH VALUES (from the board's config: max effort, max velocity, watchdog timeout);
//   - a c1's Command tab opens a console on a twin started from driver_moteus' c1 dump (2 A current limit, 157.474 Kv, no
//     servopos bounds), an r4.11's on the r4.11 dump (4 A); `conf get motor.Kv` typed in the console answers with that board's value;
//   - key elements are MEASURED (visible, non-zero, inside the viewport, not covered), not just present.
//
//   node tests/test_fivebar_parts_pages.js
// IO_DIAG_SHOTS=<dir> saves the screenshots there; IO_DIAG_PORT=<port> serves on that port (a lane's own, e.g. 8843). Nothing here opens a port: the plugin is a replay, the console a twin.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const PLUGINS = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-fivebar');
const ADAPTER = 'host/usb1/port-1-3/usb-1-3';
const at = (rel) => `${ADAPTER}/can/${rel}`;
const SHOTS = process.env.IO_DIAG_SHOTS || '';
const GIM = 'steadywin-gim4305-10';
const JOINTS = { 11: 'j1', 12: 'j2', 13: 'c1', 14: 'w1', 15: 'w2', 16: 'w3', 17: 'claw' };
const MEASURED = [];

// visible, non-zero size, inside the viewport, and the element itself (or a child) is what is on top at its centre
async function measure(page, selector, what) {
  const box = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const top = document.elementFromPoint(cx, cy);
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
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'fivebar-parts-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: PLUGINS, args: process.env.IO_DIAG_PORT ? ['--port', process.env.IO_DIAG_PORT] : [] });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  // WHY d6 pinned (docs/peps/0023): this suite measures d6's own State / Configuration (contract blocks, flat rows, the Edit… form);
  // the default is d7 now (tests/test_state_config_splice.js), and d6 stays a pick in the Prototype picker. No assertion changed.
  require('./pin_layout').pinDetailLayout(browser, 'd6');
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  try {
    const { base } = server;
    const node = (p) => H.getJson(base, `/api/v1/node?path=${encodeURIComponent(p)}`).catch(() => ({}));
    const ready = await H.waitFor(async () => (await node(at('17/motor'))).entity && (await node(at('14'))).contract_page, 90000, 500);
    check('the replayed plugin reports the seven boards and their motors', Boolean(ready));
    await H.wait(6000); // a second diagnose: the plots have two points

    // ---- the rows: API ------------------------------------------------------------------------------------------------
    for (const id of [11, 12, 13, 14, 15, 16, 17]) {
      const board = await node(at(id)), motor = await node(at(`${id}/motor`));
      const want = id <= 13 ? ['mjbots-moteus-r4-11', 'jmc-60asm400-5-1024c'] : ['mjbots-moteus-c1', GIM];
      const got = [((board.entity || {}).identity || {}).model_id, ((motor.entity || {}).identity || {}).model_id];
      check(`CAN ${id}: the board is ${want[0]} and its motor row ${want[1]}`, JSON.stringify(got) === JSON.stringify(want), JSON.stringify(got));
      check(`CAN ${id}: the motor row hangs via its board`, (motor.entity || {}).via === at(id), JSON.stringify(motor.entity || {}).slice(0, 200));
      const wantName = id <= 13 ? 'JMC 60ASM400-5-1024C motor' : 'SteadyWin GIM4305-10 motor';
      check(`CAN ${id}: the motor row reads "${wantName}"`, (motor.entity || {}).name === wantName, (motor.entity || {}).name);
      const joint = await node(at(`${id}/${JOINTS[id]}`));
      check(`CAN ${id}: its joint is the folder's ${JOINTS[id]}`, ((joint.entity || {}).kind) === 'joint', JSON.stringify(joint.entity || {}).slice(0, 160));
    }

    const context = await H.newContext(browser, 'light');
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);

    // ---- the tree: every board and motor is a row ----------------------------------------------------------------------
    await H.open(page, base, at('14'));
    await page.waitForTimeout(800);
    const rows = await page.$$eval('[data-t6-path]', (els) => els.map((el) => [el.getAttribute('data-t6-path'), el.innerText.trim().split('\n')[0]]));
    const labelOf = (p) => (rows.find(([rowPath]) => rowPath === p) || [])[1] || '';
    check('the tree draws the four c1 boards as their own rows', [14, 15, 16, 17].every((id) => /moteus-c1 · CAN 1[4-7]/.test(labelOf(at(id)))), JSON.stringify(rows.filter(([p]) => /can\/1\d$/.test(p))));
    check('the tree draws the three r4.11 boards as their own rows', [11, 12, 13].every((id) => /moteus-r4\.11 · CAN 1[1-3]/.test(labelOf(at(id)))), JSON.stringify(rows.filter(([p]) => /can\/1\d$/.test(p))));
    const motorRows = rows.filter(([p]) => /\/motor$/.test(p)).map(([p, label]) => `${p.split('/can/')[1]}=${label}`);
    check('the tree draws all seven motor rows by name (four GIM4305-10, three 60ASM400)', motorRows.length === 7
      && motorRows.filter((r) => r.includes('SteadyWin GIM4305-10 motor')).length === 4 && motorRows.filter((r) => r.includes('JMC 60ASM400-5-1024C motor')).length === 3
      && !motorRows.some((r) => /=motor [a-z]/.test(r)), JSON.stringify(motorRows));
    await measure(page, `[data-t6-path="${at('14/motor')}"]`, 'tree row SteadyWin GIM4305-10 motor');
    await measure(page, `[data-t6-path="${at('14')}"]`, 'tree row moteus-c1 · CAN 14');
    await shot(page, 'tree-fivebar-boards-and-motors.png');

    // ---- a c1: State ---------------------------------------------------------------------------------------------------
    const tabs = await page.$$eval('[data-d6-tab]', (els) => els.map((el) => el.dataset.d6Tab));
    check('a c1 has the same five tabs as every part (docs/peps/0017)', tabs.join() === 'diagnostics,state,config,log,utilities', JSON.stringify(tabs));
    await H.goTab(page, 'state');
    await page.waitForTimeout(800);
    const link = await page.$('[data-cp-kind="link"] a[data-go]');
    check('State: the servo page links "joint w1" to its joint row', Boolean(link) && (await link.getAttribute('data-go')) === at('14/w1'), link ? await link.getAttribute('data-go') : 'no link');
    const state = await page.textContent('.d6-panel');
    check('State: the board\'s live values are drawn (position, voltage)', /position/.test(state) && /voltage/.test(state), state.slice(0, 300));
    await measure(page, '[data-cp-kind="link"] a[data-go]', 'State: joint w1 link');
    await measure(page, '[data-cp-kind="plot"] svg', 'State: Motion plot');
    await shot(page, 'c1-can14-state.png');

    // ---- a c1: Settings ------------------------------------------------------------------------------------------------
    await H.goTab(page, 'config');
    await page.waitForTimeout(500);
    const settings = await page.$$eval('[data-cp-kind="settings_form"] .cp-frow span:first-child', (els) => els.map((el) => el.innerText.trim()));
    check('Settings: the servo contract\'s settings form draws its fields', ['max effort', 'max velocity', 'watchdog timeout'].every((f) => settings.includes(f)), JSON.stringify(settings));
    // the c1 dump's values: 2 A x (Kt = 8.270 / 157.474 Kv) / 0.1 = 1.05 N.m; 500 rev/s x 2 pi = 3142 rad/s; 0.2 s
    const values = await page.$$eval('[data-cp-kind="settings_form"] .cp-frow', (rows) => Object.fromEntries(rows.map((row) => [row.querySelector('span').innerText.trim(), row.querySelector('input').value])));
    check('Settings: the form shows the board\'s VALUES, not just types', /^1\.05/.test(values['max effort'] || '') && /^3,?142/.test(values['max velocity'] || '')
      && /^0\.2/.test(values['watchdog timeout'] || ''), JSON.stringify(values));
    await measure(page, '[data-cp-kind="settings_form"]', 'Settings: settings form');
    await measure(page, '[data-cp-kind="settings_form"] .cp-frow input', 'Settings: max effort value');
    await shot(page, 'c1-can14-settings.png');

    // ---- a c1: Command, on a twin started from a c1's own dump ---------------------------------------------------------
    await H.goTab(page, 'utilities');
    check('Utilities: the "Open Command Panel" launcher, no console on the page', Boolean(await page.$('[data-d6-launcher="command"]')) && !(await page.$('[data-cmd]')));
    await shot(page, 'c1-can14-utilities.png');
    const cmd = await H.openCommandPanel(page);
    await cmd.waitForFunction(() => /console open on the firmware twin/.test((document.querySelector('.iocon-out') || {}).innerText || ''), null, { timeout: 60000 });
    await cmd.waitForTimeout(800);
    const tq = await cmd.textContent('[data-cmd-tqkey]');
    check('Command: the c1 twin\'s own current limit (2 A) and the torque it allows', /the 2 A current limit caps it at 1\.0\d N·m/.test(tq), tq);
    const limits = await cmd.textContent('[data-cmd-limits]');
    check('Command: the c1 dump has no servopos bounds', /−∞° … ∞°/.test(limits), limits);
    await cmd.fill('.iocon-in-row input', 'conf get motor.Kv');
    await cmd.press('.iocon-in-row input', 'Enter');
    await cmd.waitForFunction(() => /157\.474/.test(document.querySelector('.iocon-out').innerText), null, { timeout: 15000 }).catch(() => {});
    const out = await cmd.textContent('.iocon-out');
    check('Command: conf get motor.Kv answers the GIM4305\'s 157.474 (the c1 dump), not the JMC\'s', /157\.474/.test(out), out.slice(-300));
    await measure(cmd, '[data-cmd-dial]', 'Command: dial');
    await measure(cmd, '.iocon-in-row input', 'Command: console input');
    await measure(cmd, '[data-cmd-stop]', 'Command: STOP button');
    await shot(cmd, 'c1-can14-command.png');
    await cmd.close();

    // ---- an r4.11 beside it: the r4.11 dump ----------------------------------------------------------------------------
    await H.open(page, base, at('11'), 'command');
    check('an old ?page=command link opens Utilities, where the launcher is', (await H.tabOf(page)) === 'utilities', await H.tabOf(page));
    const cmd11 = await H.openCommandPanel(page);
    await cmd11.waitForFunction(() => /console open on the firmware twin/.test((document.querySelector('.iocon-out') || {}).innerText || ''), null, { timeout: 60000 });
    await cmd11.waitForTimeout(800);
    const tq11 = await cmd11.textContent('[data-cmd-tqkey]');
    check('Command: an r4.11 keeps the r4.11 dump (4 A)', /the 4 A current limit/.test(tq11), tq11);
    await shot(cmd11, 'r4-11-can11-command.png');
    await cmd11.close();

    // ---- the GIM4305 row ------------------------------------------------------------------------------------------------
    await H.open(page, base, at('14/motor'));
    await page.waitForTimeout(600);
    const motorHead = await page.textContent('.d6-head');
    check('the GIM4305 row is named as its part, keeps its robotparts id and the hardware folder, no USB chip, no "never heard"',
      motorHead.includes('SteadyWin GIM4305-10 motor') && motorHead.includes(GIM)
      && /from the hardware folder bam_fb_v2/.test(motorHead) && !/USB/.test(motorHead) && !/never heard/.test(motorHead), motorHead.slice(0, 300));
    await measure(page, '.d6-head', 'GIM4305 row header');
    await shot(page, 'gim4305-can14-motor-row.png');

    // ---- the joint w1: driver c1 + motor GIM4305 ------------------------------------------------------------------------
    await H.open(page, base, at('14/w1'));
    await page.waitForSelector('[data-d6-assembly]', { timeout: 15000 });
    const parts = await page.$$eval('[data-d6-assembly] tbody tr', (trs) => trs.map((tr) => [...tr.cells].slice(0, 3).map((c) => c.innerText.trim())));
    check('the joint w1 lists its c1 and its GIM4305, both opening their rows', JSON.stringify(parts) === JSON.stringify([['driver', 'mjbots-moteus-c1', 'open'], ['motor', GIM, 'open']]), JSON.stringify(parts));
    await shot(page, 'joint-w1-parts.png');

    check('no console errors or failed requests', watch.errors.length === 0, watch.errors.join(' | '));
    if (SHOTS) fs.writeFileSync(path.join(SHOTS, 'measured.json'), JSON.stringify(MEASURED, null, 1));
    await context.close();
  } catch (error) {
    check('the run finished without throwing', false, error.stack || String(error));
  } finally {
    await browser.close();
    H.stopServer(server.child);
  }
  H.summary();
})();
