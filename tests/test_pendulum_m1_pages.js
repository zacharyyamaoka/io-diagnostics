// Pendulum Milestone 1 in the real page (docs/peps/0008, amending PEP 0007), on fixture F1 + tests/fixtures/plugins-pendulum-m1
// (driver_moteus' plugin replayed: no hardware, never :8820-8822):
//   - the adapter (fdcanusb 272813EF) opens on robot_models' CAN_BUS page: bus state from `can status`, unread counters as "—";
//   - CAN 11's servo page links "→ joint can11_hinge", and the link opens the joint's row;
//   - the joint lists the parts the hardware folder names (driver, motor, gearbox) with their robotparts ids; driver and motor
//     open their rows, the gearbox (bolted) has none;
//   - the motor row says it comes from the hardware folder: no borrowed USB chip, no "never heard".
//
//   node tests/test_pendulum_m1_pages.js
// IO_DIAG_SHOTS=<dir> saves the screenshots there; IO_DIAG_VIDEO=<dir> also records the click-through (adapter -> board -> joint ->
// motor) as a webm there.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const PLUGINS = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-pendulum-m1');
const ADAPTER = 'host/usb1/port-1-3/usb-1-3';
const BOARD = `${ADAPTER}/can/11`;
const JOINT = `${BOARD}/can11_hinge`;
const MOTOR = `${BOARD}/motor`;
const SHOTS = process.env.IO_DIAG_SHOTS || '';
const VIDEO = process.env.IO_DIAG_VIDEO || '';

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'pendulum-m1-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: PLUGINS });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  const panel = (page) => page.textContent('.d6-panel');
  try {
    const { base } = server;
    const ready = await H.waitFor(async () => {
      const adapter = await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(ADAPTER)}`).catch(() => ({}));
      const joint = await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(JOINT)}`).catch(() => ({}));
      return adapter.contract_page && joint.entity;
    }, 90000, 500);
    check('the replayed plugin reports the adapter reading and the joint row', Boolean(ready));
    await H.wait(6000); // a second diagnose: the plots have two points
    const context = await H.newContext(browser, 'light');
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);

    // ---- the adapter: CAN_BUS page -----------------------------------------------------------------------------------
    await H.open(page, base, ADAPTER, 'page-0');
    await page.waitForTimeout(1200);
    const bus = await panel(page);
    check('the adapter is drawn with the CAN bus contract page', Boolean(await page.$('[data-cp-page="can_bus"]')) && /contract can_bus/.test(bus), bus.slice(0, 200));
    check('the adapter\'s address reads as a USB address, not raw JSON', /USB 0483:5740 · 272813EF · port 1-3/.test(bus) && !/vendor_id/.test(bus), bus.slice(0, 600));
    check('the bus state comes from can status (active) and unread counters are "—", never 0', /state\s*active/.test(bus) && /transmit errors \(TEC\)\s*—/.test(bus), bus.slice(0, 500));
    await shot(page, 'adapter-can-bus-page.png');

    // ---- the board: its Joint link opens the joint -------------------------------------------------------------------
    await H.open(page, base, BOARD, 'page-0');
    await page.waitForTimeout(800);
    const link = await page.$('[data-cp-kind="link"] a[data-go]');
    check('the servo page\'s Joint link is a link to the joint row', Boolean(link) && (await link.getAttribute('data-go')) === JOINT,
      link ? await link.getAttribute('data-go') : await page.textContent('[data-cp-kind="link"]'));
    await shot(page, 'board-servo-page-joint-link.png');
    await link.click();
    await page.waitForFunction((p) => S.node && S.node.node.path === p, JOINT, { timeout: 15000 });
    await page.waitForTimeout(600);

    // ---- the joint: the parts its folder names ---------------------------------------------------------------------
    const rows = await page.$$eval('[data-d6-assembly] tbody tr', (trs) => trs.map((tr) => [...tr.cells].map((c) => c.innerText.trim())));
    check('the joint lists driver, motor, gearbox with their robotparts ids',
      JSON.stringify(rows.map((r) => r.slice(0, 2))) === JSON.stringify([['driver', 'mjbots-moteus-r4-11'], ['motor', 'jmc-60asm200-5-1024c'], ['gearbox', 'stepperonline-ad60-g10-d14']]),
      JSON.stringify(rows));
    check('driver and motor open their rows; the bolted gearbox has none', rows[0][2] === 'open' && rows[1][2] === 'open' && /bolted/.test(rows[2][2]), JSON.stringify(rows));
    const jointHead = await page.textContent('.d6-head');
    check('the joint says it comes from the hardware folder', /from the hardware folder pendulum_can11/.test(jointHead) && !/never heard/.test(jointHead), jointHead.slice(0, 200));
    await shot(page, 'joint-can11-hinge-parts.png');

    // ---- the motor: no borrowed USB chip, no "never heard" ------------------------------------------------------------
    await page.click('[data-d6-assembly] tr[data-role="motor"] a[data-go]');
    await page.waitForFunction((p) => S.node && S.node.node.path === p, MOTOR, { timeout: 15000 });
    await page.waitForTimeout(600);
    const motorHead = await page.textContent('.d6-head');
    check('the motor row has no USB chip and no "never heard"; it names the hardware folder', !/USB/.test(motorHead) && !/never heard/.test(motorHead)
      && /from the hardware folder pendulum_can11/.test(motorHead), motorHead.slice(0, 200));
    await shot(page, 'motor-row-from-hardware-folder.png');
    const boardHead = await (async () => { await H.open(page, base, BOARD); return page.textContent('.d6-head'); })();
    check('the board still shows its CAN badge and when it was heard', /CAN 11/.test(boardHead) && /heard|ago|just now/.test(boardHead), boardHead.slice(0, 200));
    check('no console errors or failed requests', watch.errors.length === 0, watch.errors.join(' | '));
    await context.close();

    // ---- the click-through, recorded -----------------------------------------------------------------------------------
    if (VIDEO) {
      fs.mkdirSync(VIDEO, { recursive: true });
      const recorded = await H.newContext(browser, 'light', { recordVideo: { dir: VIDEO, size: H.VIEWPORT } });
      const tour = await recorded.newPage();
      await H.open(tour, base, 'host');
      await tour.waitForTimeout(1500);
      await tour.click(`[data-t6-path="${ADAPTER}"]`);
      await tour.waitForFunction((p) => S.node && S.node.node.path === p, ADAPTER, { timeout: 15000 });
      await tour.click('[data-d6-tab="page-0"]');
      await tour.waitForTimeout(2500);
      await tour.click(`[data-t6-path="${BOARD}"]`);
      await tour.waitForFunction((p) => S.node && S.node.node.path === p, BOARD, { timeout: 15000 });
      await tour.waitForTimeout(800);
      if (!(await tour.$('[data-cp-kind="link"] a[data-go]'))) await tour.click('[data-d6-tab="page-0"]');
      await tour.waitForTimeout(2200);
      await tour.click('[data-cp-kind="link"] a[data-go]');
      await tour.waitForFunction((p) => S.node && S.node.node.path === p, JOINT, { timeout: 15000 });
      await tour.waitForTimeout(3000);
      await tour.click('[data-d6-assembly] tr[data-role="motor"] a[data-go]');
      await tour.waitForFunction((p) => S.node && S.node.node.path === p, MOTOR, { timeout: 15000 });
      await tour.waitForTimeout(3000);
      const video = tour.video();
      await recorded.close();
      const file = await video.path();
      fs.renameSync(file, path.join(VIDEO, 'adapter-board-joint-motor.webm'));
    }
  } catch (error) {
    check('the run finished without throwing', false, error.stack || String(error));
  } finally {
    await browser.close();
    H.stopServer(server.child);
  }
  H.summary();
})();
