#!/usr/bin/env node
// Screenshots for the camera routes (lane camera-routes, 2026-12-10), from a RUNNING RobotDx server, with key elements MEASURED
// (getBoundingClientRect: visible, non-zero, inside the viewport, not covered by another element), not just present.
// The server must already run (hardware off: a FAKE door + two twin D435s), e.g. on 8843:
//   fake door:  uv run --project /home/bam/driver_obsbot --extra hardware python tests/fixtures/plugins-obsbot-door/fake_door.py --port 47961 --scratch DIR
//   server:     uv run python io_diagnostics/cli.py serve --machine tests/fixtures/plugins-two-realsense/machine.json --plugins DIR --port 8843 --no-udev
//               (DIR: obsbot_door.toml with @DOOR@ = 127.0.0.1:47961, and two_realsense.toml with {here} filled)
//
//   /usr/bin/node docs/record_camera_routes.js http://127.0.0.1:8843 OUT_DIR
'use strict';

const H = require('../tests/entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const fs = require('fs');
const path = require('path');

const BASE = process.argv[2] || 'http://127.0.0.1:8843';
const OUT = path.resolve(process.argv[3] || path.join(H.ROOT, 'reports', 'media', 'camera-routes-2026-12-10'));
const DOOR = 'host/obsbot-cell-3lf70284';
const RS = { overhead: 'host/usb6/port-6-1/usb-6-1', side: 'host/usb6/port-6-2/usb-6-2' };
const measured = {};

async function measure(page, shotName, selectors) {
  const rows = await page.evaluate((sels) => sels.map(([label, sel]) => {
    const el = document.querySelector(sel);
    if (!el) return { label, sel, found: false };
    el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const top = document.elementFromPoint(cx, cy);
    const style = getComputedStyle(el);
    return { label, sel, found: true, x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height),
      visible: style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) > 0,
      inView: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
      notCovered: !!top && (top === el || el.contains(top) || top.contains(el)) };
  }), selectors);
  measured[shotName] = rows;
  for (const row of rows) {
    const ok = row.found && row.visible && row.w > 0 && row.h > 0 && row.inView && row.notCovered;
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${shotName}: ${row.label.padEnd(28)} ${row.found ? `${row.x},${row.y} ${row.w}x${row.h} view=${row.inView} uncovered=${row.notCovered}` : 'missing'}`);
  }
}

async function shot(page, name) {
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
  console.log(`  ${name}.png`);
}

async function typeLine(page, line) {
  const input = page.locator('.iocon-in-row input');
  await input.click();
  await input.fill(line);
  await input.press('Enter');
}

const consoleText = (page) => page.evaluate(() => (document.querySelector('[data-cmd-term]') || {}).innerText || '');

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  const errors = H.watchErrors(page, BASE);

  // 1. the door's row: four checks, all read through the door
  await H.open(page, BASE, DOOR);
  await page.waitForTimeout(800);
  await shot(page, 'door-row');
  await measure(page, 'door-row', [['entity title', '.d6-name'], ['tab bar', '.d6-tabs']]);

  // 2. its Command tab: the same "Aim the picture", its camera behind the door
  await H.goTab(page, 'command');
  await page.waitForFunction(() => { const img = document.querySelector('[data-g-img]'); return img && img.naturalWidth > 0; }, null, { timeout: 60000 });
  await typeLine(page, 'goto --pan 40 --tilt -20 --zoom 30');
  await page.waitForFunction(() => /"pan_deg": 40\.0/.test(document.querySelector('[data-cmd-term]').innerText), null, { timeout: 20000 });
  await page.waitForTimeout(2500);  // the picture after the move
  await shot(page, 'door-command');
  await measure(page, 'door-command', [['picture', '[data-g-img]'], ['pill (LAN door)', '[data-g-pill]'], ['STOP', '[data-cmd-stop]'],
    ['told-vs-now plot', '[data-g-plot]'], ['console input', '.iocon-in-row input'], ['look ◀', '[data-look="left"]']]);
  const pill = await page.evaluate(() => [document.querySelector('[data-g-pill]').textContent, document.querySelector('[data-g-pill]').title]);
  console.log(`  pill: ${JSON.stringify(pill)}`);
  console.log(`  greeting ok: ${/REAL camera on cell-3lf70284 through its obsbot-net door 127\.0\.0\.1:47961/.test(await consoleText(page))}`);
  await page.click('[data-g-center]');
  await page.waitForTimeout(1500);

  // 3. the two RealSense rows: each tab names ITS serial and streams its own twin
  for (const [where, row] of Object.entries(RS)) {
    await H.open(page, BASE, row);
    await H.goTab(page, 'command');
    await page.waitForFunction(() => /RealSense serial \d+/.test((document.querySelector('[data-cmd-term]') || {}).innerText || ''), null, { timeout: 90000 });
    await typeLine(page, 'cam.start()');
    await page.waitForFunction(() => [...document.querySelectorAll('.cam-frame img, [data-p-frame] img')].some((img) => img.naturalWidth > 0),
      null, { timeout: 60000 }).catch(() => console.log('  (no picture element matched; see the screenshot)'));
    await page.waitForTimeout(1500);
    const text = await consoleText(page);
    console.log(`  ${where}: ${(text.match(/RealSense serial \d+/) || ['none'])[0]}`);
    await shot(page, `realsense-${where}`);
    await measure(page, `realsense-${where}`, [['frame', '.cam-frame, [data-p-frame]'], ['STOP', '[data-cmd-stop]'], ['console input', '.iocon-in-row input']]);
    await page.click('[data-cmd-stop]');
    await page.waitForTimeout(800);
  }

  fs.writeFileSync(path.join(OUT, 'measured.json'), JSON.stringify(measured, null, 1));
  console.log(`page errors: ${JSON.stringify(errors.errors)}`);
  await browser.close();
})().catch((error) => { console.error(error); process.exit(1); });
