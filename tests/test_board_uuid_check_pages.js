// driver_moteus' board-uuid-vs-folder check in the real RobotDx page (lane uuid-check, 2026-12-11), on fixture F1 +
// tests/fixtures/plugins-fivebar-uuid: driver_moteus 691f0f6's plugin REPLAYED (no hardware, no port) with the shipped plugin options
// and the pinned bam_fb_v2 folder (bam_dev_pkgs 20202ff94), where the five-bar's boards answer:
//   - CAN 15 (folder: w2, uuid_prefix d28a8925) with the rack's wrist_pendulum uuid 3d5b7053-...: a WARN status "uuid 3d5b7053… doesn't
//     match the folder's d28a8925 for w2: wrong board or a stale record" (BoardUuidMismatch) and NONE of the folder's motor / joint rows;
//   - CAN 14 (folder: w1, uuid_prefix 9cd166fc) with no readable uuid: an UNKNOWN status "uuid unread: cannot confirm it is w1"
//     (BoardUuidUnread), the folder's motor and w1 rows KEPT;
//   - CAN 11, 12, 13, 16, 17 with the uuid their folder entry pins: no uuid status, motor + joint rows as before, health ok.
// The page: the mismatched board's row says WARN, its Diagnostics tab shows the uuid line and its message (the code on opening it),
// and the tree gives it no children; the unread board says UNKNOWN and keeps its children; the correct boards are untouched.
// Key elements are MEASURED (visible, non-zero size, inside the viewport, not covered), not just present.
//
//   node tests/test_board_uuid_check_pages.js
// IO_DIAG_SHOTS=<dir> saves the screenshots there; IO_DIAG_PORT=<port> serves on that port (a lane's own, 8848). Nothing here opens a port to hardware.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const PLUGINS = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-fivebar-uuid');
const ADAPTER = 'host/usb1/port-1-3/usb-1-3';
const at = (rel) => `${ADAPTER}/can/${rel}`;
const SHOTS = process.env.IO_DIAG_SHOTS || '';
const JOINTS = { 11: 'j1', 12: 'j2', 13: 'c1', 14: 'w1', 15: 'w2', 16: 'w3', 17: 'claw' };
const GOOD = [11, 12, 13, 16, 17];
const WRONG = 15, UNREAD = 14;
const MEASURED = [];
const isUuidCheck = (c) => /: uuid$/.test(c.name);
const headLevel = (page) => page.evaluate(() => document.querySelector('.d6-head .d-title').lastElementChild.innerText.trim().toLowerCase());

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
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'uuid-check-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: PLUGINS, args: process.env.IO_DIAG_PORT ? ['--port', process.env.IO_DIAG_PORT] : [] });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  try {
    const { base } = server;
    const node = (p) => H.getJson(base, `/api/v1/node?path=${encodeURIComponent(p)}`).catch(() => ({}));
    const exists = (r) => Boolean(r && (r.entity || r.node));
    const ready = await H.waitFor(async () => (await node(at('17/motor'))).entity && ((await node(at(WRONG))).checks || []).some(isUuidCheck), 90000, 500);
    check('the replayed plugin reports the boards and the uuid checks', Boolean(ready));
    await H.wait(3000);

    // ---- the API: the status, its values, the rows -----------------------------------------------------------------------
    const wrong = await node(at(WRONG));
    const wrongChecks = (wrong.checks || []).filter(isUuidCheck);
    check('CAN 15: exactly one uuid status, WARN BoardUuidMismatch', wrongChecks.length === 1 && wrongChecks[0].level === 'warn' && wrongChecks[0].code === 'BoardUuidMismatch', JSON.stringify(wrongChecks.map((c) => [c.level, c.code])));
    check('CAN 15: the message names both uuids\' prefixes and the joint', wrongChecks[0] && wrongChecks[0].message === "uuid 3d5b7053… doesn't match the folder's d28a8925 for w2: wrong board or a stale record", (wrongChecks[0] || {}).message);
    const wrongValues = Object.fromEntries(((wrongChecks[0] || {}).values || []).map((v) => [v.key, v.value]));
    check('CAN 15: values carry the full uuid read, the folder\'s prefix and the joint', wrongValues.uuid === '3d5b7053-3d4b-4ec5-82a6-5e78b8e27973' && wrongValues.folder_uuid_prefix === 'd28a8925' && wrongValues.joint === 'w2', JSON.stringify(wrongValues));
    check('CAN 15: the board\'s own level is warn (set by that status)', ((wrong.node || {}).level) === 'warn' && /uuid 3d5b7053/.test(((wrong.node || {}).message) || ''), JSON.stringify((wrong.node || {}).own));
    check('CAN 15: the other four of its own checks stay ok (the board does answer)', (wrong.checks || []).filter((c) => !isUuidCheck(c)).every((c) => c.level === 'ok'), JSON.stringify((wrong.checks || []).map((c) => [c.name, c.level])));
    for (const rel of ['15/motor', '15/w2']) check(`CAN 15: no "${rel}" row (the folder's rows are not put on another unit)`, !exists(await node(at(rel))), JSON.stringify(await node(at(rel))).slice(0, 120));
    check('CAN 15: the board has no children at all', ((wrong.node || {}).children || []).length === 0, JSON.stringify((wrong.node || {}).children));

    const unread = await node(at(UNREAD));
    const unreadChecks = (unread.checks || []).filter(isUuidCheck);
    check('CAN 14: exactly one uuid status, UNKNOWN BoardUuidUnread', unreadChecks.length === 1 && unreadChecks[0].level === 'unknown' && unreadChecks[0].code === 'BoardUuidUnread', JSON.stringify(unreadChecks.map((c) => [c.level, c.code])));
    check('CAN 14: the message says the uuid is unread and which joint it cannot confirm', (unreadChecks[0] || {}).message === 'uuid unread: cannot confirm it is w1', (unreadChecks[0] || {}).message);
    const unreadValues = Object.fromEntries(((unreadChecks[0] || {}).values || []).map((v) => [v.key, v.value]));
    check('CAN 14: values are unread / 9cd166fc / w1', unreadValues.uuid === 'unread' && unreadValues.folder_uuid_prefix === '9cd166fc' && unreadValues.joint === 'w1', JSON.stringify(unreadValues));
    const keptMotor = await node(at('14/motor')), keptJoint = await node(at('14/w1'));
    check('CAN 14: keeps its motor row (via the board) and its joint w1', (keptMotor.entity || {}).via === at(14) && ((keptJoint.entity || {}).kind) === 'joint', JSON.stringify([keptMotor.entity, keptJoint.entity]).slice(0, 240));

    for (const id of GOOD) {
      const board = await node(at(id)), motor = await node(at(`${id}/motor`)), joint = await node(at(`${id}/${JOINTS[id]}`));
      check(`CAN ${id}: no uuid status, no warning, level ok`, !(board.checks || []).some(isUuidCheck) && ((board.node || {}).level) === 'ok', JSON.stringify([(board.node || {}).level, (board.checks || []).map((c) => c.name)]));
      check(`CAN ${id}: its id check names the uuid it read, motor row via the board and joint ${JOINTS[id]} kept`, (motor.entity || {}).via === at(id) && ((joint.entity || {}).kind) === 'joint'
        && (board.checks || []).some((c) => /: id$/.test(c.name) && /UUID [0-9a-f]{8}/.test(c.message)), JSON.stringify([(motor.entity || {}).via, (joint.entity || {}).kind]));
    }

    const context = await H.newContext(browser, 'light');
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);

    // ---- the tree ----------------------------------------------------------------------------------------------------------
    await H.open(page, base, at(WRONG));
    await page.waitForTimeout(800);
    const paths = await page.$$eval('[data-t6-path]', (els) => els.map((el) => el.getAttribute('data-t6-path')));
    check('tree: CAN 15 is a row with NO motor or joint row under it', paths.includes(at(WRONG)) && !paths.some((p) => p.startsWith(at(`${WRONG}/`))), JSON.stringify(paths.filter((p) => /can\/15/.test(p))));
    check('tree: CAN 14 keeps its motor and w1 rows, and every correct board keeps its motor and joint rows', paths.includes(at('14/motor')) && paths.includes(at('14/w1'))
      && GOOD.every((id) => paths.includes(at(`${id}/motor`)) && paths.includes(at(`${id}/${JOINTS[id]}`))), JSON.stringify(paths.filter((p) => /\/can\/1\d\//.test(p))));
    await measure(page, `[data-t6-path="${at(WRONG)}"]`, 'tree row CAN 15 (the mismatched board)');
    await measure(page, `[data-t6-path="${at('14/motor')}"]`, 'tree row CAN 14 motor (kept)');
    await shot(page, 'tree-uuid-check.png');

    // ---- the mismatched board: header + Diagnostics ---------------------------------------------------------------------------
    await page.waitForSelector('[data-code="BoardUuidMismatch"]', { timeout: 15000 });
    const head = await page.textContent('.d6-head');
    check('CAN 15 header: pill says warn, and the mismatch message is in full', (await headLevel(page)) === 'warn' && head.includes("uuid 3d5b7053… doesn't match the folder's d28a8925 for w2: wrong board or a stale record"), head.slice(0, 300));
    const row = '[data-code="BoardUuidMismatch"]';
    const rowName = await page.textContent(`${row} .dx-nt`), rowText = await page.textContent(`${row} .dx-mt`);
    const pill = await page.textContent(`${row} .dx-s`);
    check('CAN 15 Diagnostics: a "uuid" row with the mismatch message and a WARN pill', rowName.trim() === 'uuid' && /uuid 3d5b7053… doesn't match the folder's d28a8925 for w2/.test(rowText) && /warn/i.test(pill), `${rowName} | ${rowText.slice(0, 160)} | ${pill}`);
    check('CAN 15 Diagnostics: it is the only problem row (the other four are ok)', (await page.$$eval('.d6-panel [data-diagnostic][data-code]', (els) => els.map((el) => el.dataset.code))).join() === 'BoardUuidMismatch', 'rows');
    await measure(page, '.d6-head', 'CAN 15 header');
    await measure(page, `${row} .dx-line`, 'CAN 15 Diagnostics: the uuid row');
    await measure(page, `${row} .dx-s`, 'CAN 15 Diagnostics: the uuid row\'s WARN pill');
    await page.click(`${row} .dx-line`);
    await page.waitForSelector(`${row} .dx-code`, { timeout: 5000 });
    check('CAN 15 Diagnostics: opening the row shows its code BoardUuidMismatch', (await page.textContent(`${row} .dx-code`)).trim() === 'BoardUuidMismatch');
    await measure(page, `${row} .dx-full`, 'CAN 15 Diagnostics: the opened row\'s full message');
    await shot(page, 'can15-wrong-uuid-diagnostics.png');

    // ---- the unread board ----------------------------------------------------------------------------------------------------
    await H.open(page, base, at(UNREAD));
    await page.waitForSelector('[data-code="BoardUuidUnread"]', { timeout: 15000 });
    const urow = '[data-code="BoardUuidUnread"]';
    const urowName = await page.textContent(`${urow} .dx-nt`), urowText = await page.textContent(`${urow} .dx-mt`);
    check('CAN 14 Diagnostics: a "uuid" row "uuid unread: cannot confirm it is w1" with an UNKNOWN pill', urowName.trim() === 'uuid' && urowText.trim() === 'uuid unread: cannot confirm it is w1' && /unknown/i.test(await page.textContent(`${urow} .dx-s`)), urowText.slice(0, 160));
    check('CAN 14 header: pill says unknown, not warn', (await headLevel(page)) === 'unknown', await headLevel(page));
    await measure(page, `${urow} .dx-line`, 'CAN 14 Diagnostics: the uuid row');
    await measure(page, `${urow} .dx-s`, 'CAN 14 Diagnostics: the uuid row\'s UNKNOWN pill');
    await page.click(`${urow} .dx-line`);
    await page.waitForSelector(`${urow} .dx-code`, { timeout: 5000 });
    check('CAN 14 Diagnostics: opening the row shows its code BoardUuidUnread', (await page.textContent(`${urow} .dx-code`)).trim() === 'BoardUuidUnread');
    const below = await page.textContent('.d6-panel');
    check('CAN 14 Diagnostics: the folder\'s rows are listed under it (SteadyWin GIM4305-10 motor, w1)', /SteadyWin GIM4305-10 motor/.test(below) && /\bw1\b/.test(below), below.slice(-300));
    await shot(page, 'can14-unread-uuid-diagnostics.png');

    // ---- a correct board: untouched ---------------------------------------------------------------------------------------------
    for (const id of GOOD) {
      await H.open(page, base, at(id));
      await page.waitForTimeout(500);
      const names = await page.$$eval('.d6-panel [data-code] .dx-nt', (els) => els.map((el) => el.innerText.trim()));
      check(`CAN ${id} page: four rows (config firmware id servo), no uuid row, no problem row, pill ok`, names.slice().sort().join() === 'config,firmware,id,servo' && !(await page.$('.d6-panel [data-diagnostic][data-code]')) && (await headLevel(page)) === 'ok', JSON.stringify([names, await headLevel(page)]));
      if (id === 13) {
        await measure(page, '.d6-head', 'CAN 13 (a correct board) header');
        await shot(page, 'can13-correct-uuid-diagnostics.png');
      }
    }

    check('no console errors or failed requests', watch.errors.length === 0, watch.errors.join(' | '));
    if (SHOTS) fs.writeFileSync(path.join(SHOTS, 'measured-uuid-check.json'), JSON.stringify(MEASURED, null, 1));
    await context.close();
  } catch (error) {
    check('the run finished without throwing', false, error.stack || String(error));
  } finally {
    await browser.close();
    H.stopServer(server.child);
  }
  H.summary();
})();
