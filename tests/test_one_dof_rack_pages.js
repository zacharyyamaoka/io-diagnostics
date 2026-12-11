// The one-DOF test rack's six moteus boards in the real page (lane rack-pages, 2026-12-11; lane rack-gaps the same day), on fixture F1
// (fdcanusb 272813EF, the rack's own adapter serial) + tests/fixtures/plugins-one-dof-rack: driver_moteus 61c9ae7's plugin replayed on
// its fake bus with the SHIPPED plugins.d/moteus_servo.toml options (pendulum_can11@8259aa9da + one_dof_test_rack@8259aa9da folders,
// one_dof_test_rack_parts:JOINT_PARTS @ 8259aa9da). For every board CAN 1/11/12/13/14/15, on its own page (/?sel=<board path>),
// MEASURED (visible, non-zero, inside the viewport, not covered):
//   - the board row with its adapter as its parent (the tree's adapter row above it; the API's ancestors name the adapter);
//   - the motor row under it (via the board), named as its part (CAN 15: "SteadyWin GIM motor (model unidentified)");
//   - the gearbox with its plate, wherever the folder declares one: CAN 11-13 declare a gearbox (stepperonline-ad60-g10-d14), only
//     CAN 11 a plate (bam-robotics-1-dof-arm-plate, from the robot description); CAN 1/14/15 declare none (integrated GIM servos).
//     A gearbox is a line on the joint's parts table, never a row (diagnostics.ROW_OF_ROLE, io-diagnostics PEP 0007).
//   - each joint's bolted body from JOINT_PARTS, as a line on its joint page (CAN 12 hub, 13 stop plate, 14 marker disc, 1 GIM43
//     hardstop, 15 GIM43 arm);
//   - the joint sign the page shows equals the folder's, with its provenance (CAN 12/13/14 -1, CAN 1 +1 measured; 11/15 +1 nominal):
//     the driver puts it on the board's reading (sources.joint), the host on the joint's node (joint_sign), d6.js in the header.
// Then tests/fixtures/plugins-one-dof-rack-silent (the same rack, CAN 11 and 12 silent): the bus expects 1, 11, 12, 13, 14, 15 and
// each silent board reads "expected by hardware folder <name> (<its can_id citation>)" (driver_moteus 61c9ae7 folder_boards).
//
//   node tests/test_one_dof_rack_pages.js
// IO_DIAG_SHOTS=<dir> saves screenshots + measured.json there; IO_DIAG_PORT=<port> serves on that port (lane rack-gaps: 8846; the
// silent server takes the next port).
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const PLUGINS = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-one-dof-rack');
const SILENT_PLUGINS = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-one-dof-rack-silent');
const ADAPTER = 'host/usb1/port-1-3/usb-1-3';
const at = (rel) => `${ADAPTER}/can/${rel}`;
const SHOTS = process.env.IO_DIAG_SHOTS || '';
const GEARBOX = 'stepperonline-ad60-g10-d14';
const PLATE = 'bam-robotics-1-dof-arm-plate';
// the folders at bam_dev_pkgs 8259aa9da (one_dof_test_rack/*/hardware.py, pendulum_can11/hardware.py: sign + sources["sign_provenance"])
// and one_dof_test_rack_parts.JOINT_PARTS (body)
const BOARDS = {
  1: { board: 'mjbots-moteus-c1', motor: 'SteadyWin GIM4305-10 motor', joint: 'wrist_hardstop', sign: 1, provenance: 'measured', gearbox: false, plate: false, body: 'bam-robotics-rack-gim43-hardstop' },
  11: { board: 'mjbots-moteus-r4-11', motor: 'JMC 60ASM200-5-1024C motor', joint: 'can11_hinge', sign: 1, provenance: 'nominal', gearbox: true, plate: true, body: PLATE },
  12: { board: 'mjbots-moteus-r4-11', motor: 'JMC 60ASM200-5-1024C motor', joint: 'shoulder_free', sign: -1, provenance: 'measured', gearbox: true, plate: false, body: 'bam-robotics-rack-gearbox-aruco-mount' },
  13: { board: 'mjbots-moteus-r4-11', motor: 'JMC 60ASM200-5-1024C motor', joint: 'shoulder_hardstop', sign: -1, provenance: 'measured', gearbox: true, plate: false, body: 'bam-robotics-rack-jmc60-hardstop-plate' },
  14: { board: 'mjbots-moteus-c1', motor: 'SteadyWin GIM4305-10 motor', joint: 'wrist_free', sign: -1, provenance: 'measured', gearbox: false, plate: false, body: 'bam-robotics-aruco-circle-marker-gim43' },
  15: { board: 'mjbots-moteus-c1', motor: 'SteadyWin GIM motor (model unidentified)', joint: 'wrist_pendulum', sign: 1, provenance: 'nominal', gearbox: false, plate: false, body: 'bam-robotics-rack-gim43-arm' },
};
const SILENT = { 11: 'pendulum_can11', 12: 'one_dof_test_rack' };
const MEASURED = [];

// visible, non-zero size, inside the viewport, and the element itself (or a child) is what is on top at its centre
async function measure(page, selector, what) {
  await page.evaluate((sel) => { const el = document.querySelector(sel); if (el) el.scrollIntoView({ block: 'center' }); }, selector);
  const box = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    const style = getComputedStyle(el);
    return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height), vw: innerWidth, vh: innerHeight,
      visible: style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) > 0, onTop: Boolean(top && (top === el || el.contains(top))),
      text: el.innerText.trim().split('\n')[0].slice(0, 80) };
  }, selector);
  const ok = Boolean(box && box.visible && box.w > 0 && box.h > 0 && box.x >= 0 && box.y >= 0 && box.x + box.w <= box.vw && box.y + box.h <= box.vh && box.onTop);
  MEASURED.push({ what, selector, url: page.url(), ...(box || {}), ok });
  check(`measured: ${what}`, ok, JSON.stringify(box));
  return box;
}

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'one-dof-rack-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: PLUGINS, args: process.env.IO_DIAG_PORT ? ['--port', process.env.IO_DIAG_PORT] : [] });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  const URLS = {};
  let silent = null;
  try {
    const { base } = server;
    const node = (p) => H.getJson(base, `/api/v1/node?path=${encodeURIComponent(p)}`).catch(() => ({}));
    const ready = await H.waitFor(async () => (await node(at('15/motor'))).entity && (await node(at('12/shoulder_free'))).entity, 90000, 500);
    check('the replayed plugin reports the six boards, their motors and joints', Boolean(ready));

    const context = await H.newContext(browser, 'light');
    const page = await context.newPage();
    await page.setViewportSize({ width: 1500, height: 1000 });
    const watch = H.watchErrors(page, base);

    for (const [id, want] of Object.entries(BOARDS)) {
      // ---- API: board + adapter, motor via board, joint parts ------------------------------------------------------------
      const board = await node(at(id)), motor = await node(at(`${id}/motor`)), joint = await node(at(`${id}/${want.joint}`));
      check(`CAN ${id}: the board is ${want.board}`, ((board.entity || {}).identity || {}).model_id === want.board, JSON.stringify((board.entity || {}).identity));
      const ancestors = (board.ancestors || []).map((a) => a.path || a);
      check(`CAN ${id}: the adapter fdcanusb 272813EF is the board's ancestor`, ancestors.includes(ADAPTER), JSON.stringify(ancestors));
      check(`CAN ${id}: the motor row "${want.motor}" hangs via its board`, (motor.entity || {}).via === at(id) && (motor.entity || {}).name === want.motor, JSON.stringify(motor.entity || {}).slice(0, 200));
      const assembly = (joint.entity || {}).assembly || [];
      const gear = assembly.find((a) => a.model_id === GEARBOX), plate = assembly.find((a) => a.model_id === PLATE);
      check(`CAN ${id}: the joint ${want.joint} lists ${want.gearbox ? 'its gearbox' : 'no gearbox (none declared)'}`, Boolean(gear) === want.gearbox, JSON.stringify(assembly.map((a) => a.model_id)));
      check(`CAN ${id}: the joint ${want.joint} lists ${want.plate ? 'its plate' : 'no plate (none declared)'}`, Boolean(plate) === want.plate, JSON.stringify(assembly.map((a) => a.model_id)));

      // ---- the board's page: board row under its adapter row, motor row under it -----------------------------------------
      await H.open(page, base, at(id));
      await page.waitForTimeout(600);
      URLS[id] = { board: page.url() };
      await measure(page, `[data-t6-path="${ADAPTER}"]`, `CAN ${id} page: adapter row fdcanusb 272813EF`);
      const boardBox = await measure(page, `[data-t6-path="${at(id)}"]`, `CAN ${id} page: board row`);
      const motorBox = await measure(page, `[data-t6-path="${at(`${id}/motor`)}"]`, `CAN ${id} page: motor row ${want.motor}`);
      const adapterTop = await page.evaluate((sel) => { const el = document.querySelector(sel); return el ? el.getBoundingClientRect().top : null; }, `[data-t6-path="${ADAPTER}"]`);
      check(`CAN ${id} page: the adapter row is above the board row, the motor row below it`, adapterTop !== null && boardBox && motorBox
        && adapterTop < boardBox.y && boardBox.y < motorBox.y, JSON.stringify({ adapterTop, board: boardBox && boardBox.y, motor: motorBox && motorBox.y }));
      check(`CAN ${id} page: the motor row reads "${want.motor}"`, Boolean(motorBox) && motorBox.text.includes(want.motor), motorBox && motorBox.text);
      await shot(page, `can${id}-board.png`);

      // ---- the joint's page: gearbox with its plate ---------------------------------------------------------------------
      await H.open(page, base, at(`${id}/${want.joint}`));
      await page.waitForSelector('[data-d6-assembly]', { timeout: 15000 });
      URLS[id].joint = page.url();
      if (want.gearbox) {
        const row = await page.evaluate((g) => [...document.querySelectorAll('[data-d6-assembly] tbody tr')].findIndex((tr) => tr.innerText.includes(g)), GEARBOX);
        if (row >= 0) await measure(page, `[data-d6-assembly] tbody tr:nth-child(${row + 1})`, `CAN ${id} joint page: gearbox line ${GEARBOX}`);
        else check(`CAN ${id} joint page: gearbox line ${GEARBOX}`, false, 'not in the parts table');
        // WHY no gearbox ROW (io-diagnostics PEP 0007): a bolted part (gearbox, plate) is a line on its joint's "Built from" table,
        // marked "bolted · no row"; only drivers and motors get rows (driver_moteus diagnostics.ROW_OF_ROLE). Pinned so a change shows.
        const gearRow = await page.$$eval('[data-t6-path]', (els, g) => els.some((el) => el.innerText.includes(g)), GEARBOX);
        check(`CAN ${id}: the gearbox ${GEARBOX} is a joint line, not a tree row (PEP 0007)`, !gearRow, 'a tree row names the gearbox');
      }
      if (want.plate) {
        const row = await page.evaluate((g) => [...document.querySelectorAll('[data-d6-assembly] tbody tr')].findIndex((tr) => tr.innerText.includes(g)), PLATE);
        if (row >= 0) await measure(page, `[data-d6-assembly] tbody tr:nth-child(${row + 1})`, `CAN ${id} joint page: plate line ${PLATE}`);
        else check(`CAN ${id} joint page: plate line ${PLATE}`, false, 'not in the parts table');
      }
      // ---- the bolted body JOINT_PARTS gives this joint: a line on its parts table ------------------------------------------
      if (want.body !== PLATE) {
        const row = await page.evaluate((g) => [...document.querySelectorAll('[data-d6-assembly] tbody tr')].findIndex((tr) => tr.dataset.model === g), want.body);
        if (row >= 0) await measure(page, `[data-d6-assembly] tbody tr:nth-child(${row + 1})`, `CAN ${id} joint page: body line ${want.body}`);
        else check(`CAN ${id} joint page: body line ${want.body}`, false, 'not in the parts table');
      }
      // ---- the joint sign shown, with how it is known ------------------------------------------------------------------
      const signApi = joint.joint_sign || {};
      check(`CAN ${id}: the API's joint_sign is ${want.sign} ${want.provenance}, read off its board`, signApi.sign === want.sign
        && signApi.provenance === want.provenance && signApi.board === at(id) && Boolean(signApi.source), JSON.stringify(signApi));
      const signBox = await measure(page, '[data-d6-sign]', `CAN ${id} joint page: sign line`);
      const shown = signBox ? /sign ([+−-]1)/.exec(signBox.text) : null;
      const value = shown ? Number(shown[1].replace('−', '-')) : null;
      const full = await page.evaluate(() => (document.querySelector('[data-d6-sign]') || {}).innerText || '');
      check(`CAN ${id}: the joint page shows the folder's sign ${want.sign} · ${want.provenance} · its source`, value === want.sign
        && full.includes(want.provenance) && full.includes(signApi.source || '\u0000'), JSON.stringify(full));
      await shot(page, `can${id}-joint-${want.joint}.png`);
    }

    check('no console errors or failed requests', watch.errors.length === 0, watch.errors.join(' | '));
    await context.close();

    // ---- the same rack with CAN 11 and 12 silent: expected by the hardware folders ----------------------------------------
    const silentRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'one-dof-rack-silent-'));
    silent = await H.startServer(silentRoot, 'F1', {}, { plugins: SILENT_PLUGINS, args: process.env.IO_DIAG_PORT ? ['--port', String(Number(process.env.IO_DIAG_PORT) + 1)] : [] });
    const sbase = silent.base;
    const snode = (p) => H.getJson(sbase, `/api/v1/node?path=${encodeURIComponent(p)}`).catch(() => ({}));
    const sready = await H.waitFor(async () => ((await snode(at('12'))).checks || []).some((c) => /expected by/.test(c.message || '')), 90000, 500);
    check('silent rack: CAN 12 reports, not answering', Boolean(sready));
    const bus = await snode(`${ADAPTER}/can`);
    const values = Object.fromEntries((bus.checks || []).flatMap((c) => (c.values || []).map((v) => [v.key, v.value])));
    check('silent rack: fdcanusb 272813EF expects 1, 11, 12, 13, 14, 15 (the hardware folders)', values.expected_ids === '1, 11, 12, 13, 14, 15'
      && /hardware folder/.test(values.expected_by || ''), JSON.stringify({ expected_ids: values.expected_ids, expected_by: values.expected_by }));
    const scontext = await H.newContext(browser, 'light');
    const spage = await scontext.newPage();
    await spage.setViewportSize({ width: 1500, height: 1000 });
    const swatch = H.watchErrors(spage, sbase);
    for (const [id, folder] of Object.entries(SILENT)) {
      const board = await snode(at(id));
      const message = ((board.checks || []).find((c) => /expected by/.test(c.message || '')) || {}).message || '';
      check(`silent rack: CAN ${id} reads "expected by hardware folder ${folder} (<citation>)"`, new RegExp(`expected by hardware folder ${folder} \\(.+\\)`).test(message), message);
      await H.open(spage, sbase, at(id));
      await spage.waitForTimeout(600);
      // the smallest element on the page that says it, measured
      const tagged = await spage.evaluate((words) => {
        const hits = [...document.querySelectorAll('#detail *')].filter((el) => el.children.length === 0 && (el.innerText || '').includes(words));
        hits.forEach((el, i) => { if (i === 0) el.setAttribute('data-probe-expected', '1'); });
        return hits.length;
      }, `expected by hardware folder ${folder}`);
      if (tagged) await measure(spage, '[data-probe-expected]', `silent rack: CAN ${id} page: "expected by hardware folder ${folder}"`);
      else check(`silent rack: CAN ${id} page: "expected by hardware folder ${folder}"`, false, 'not on the page');
      URLS[`silent-${id}`] = { board: spage.url() };
      await shot(spage, `silent-can${id}-board.png`);
    }
    check('silent rack: no console errors or failed requests', swatch.errors.length === 0, swatch.errors.join(' | '));
    await scontext.close();
    if (SHOTS) fs.writeFileSync(path.join(SHOTS, 'measured.json'), JSON.stringify({ urls: URLS, measured: MEASURED }, null, 1));
  } catch (error) {
    check('the run finished without throwing', false, error.stack || String(error));
  } finally {
    await browser.close();
    H.stopServer(server.child);
    if (silent) H.stopServer(silent.child);
  }
  H.summary();
})();
