#!/usr/bin/env node
// Screenshots of the RealSense Configuration tab on the pilot cell's two D435s (lane rs-config, 2026-12-10), from a RUNNING RobotDx
// server on the SHIPPED intel_rgbd declaration over driver_realsense's own fake SDK (hardware off), with key elements MEASURED
// (getBoundingClientRect: visible, non-zero, inside the viewport, not covered by another element), not just present.
//
//   /usr/bin/python3 tests/fixtures/realsense-fake-sdk/fake_cell.py --port 8844        (the server, in the device-free sandbox)
//   /usr/bin/node docs/record_rs_config.js http://127.0.0.1:8844 OUT_DIR
'use strict';

const H = require('../tests/entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const fs = require('fs');
const path = require('path');

const BASE = process.argv[2] || 'http://127.0.0.1:8844';
const OUT = path.resolve(process.argv[3] || path.join(H.ROOT, 'reports', 'media', 'rs-config-2026-12-10'));
const RS = { overhead: 'host/usb6/port-6-1/usb-6-1', side: 'host/usb6/port-6-2/usb-6-2' };
const measured = {};
const facts = {};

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
      text: (el.value !== undefined && el.tagName === 'INPUT' ? el.value : el.textContent || '').trim().slice(0, 120),
      visible: style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) > 0,
      inView: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
      notCovered: !!top && (top === el || el.contains(top) || top.contains(el)) };
  }), selectors);
  measured[shotName] = rows;
  for (const row of rows) {
    row.ok = row.found && row.visible && row.w > 0 && row.h > 0 && row.inView && row.notCovered;
    console.log(`${row.ok ? 'PASS' : 'FAIL'}  ${shotName}: ${row.label.padEnd(30)} ${row.found ? `${row.x},${row.y} ${row.w}x${row.h} view=${row.inView} uncovered=${row.notCovered} "${row.text}"` : 'missing'}`);
  }
}

async function shot(page, name) {
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
  console.log(`  ${name}.png`);
}

// a setting's row: its dot-notation folder is data-er-parent, its last word data-er-id (d6-rows.js rowAttrs)
const rowSel = (key) => { const at = key.lastIndexOf('.'); return `[data-er-row][data-er-parent="${key.slice(0, at)}"][data-er-id="${key.slice(at + 1)}"]`; };
const valueOf = (page, key) => page.evaluate((sel) => {
  const row = document.querySelector(sel);
  if (!row) return null;
  const input = row.querySelector('input[data-er-cfg]');
  return input ? input.value : (row.querySelector('.d6-cv-t') || {}).textContent;
}, rowSel(key));

async function openConfig(page, row) {
  await H.open(page, BASE, row);
  await H.goTab(page, 'config');
  await page.waitForSelector(rowSel('color.gain'), { timeout: 30000 });
}

async function startEditing(page) {
  await page.click('[data-er-start]');
  await page.waitForSelector('[data-er-modal]');
  facts.modal = await page.evaluate(() => document.querySelector('[data-er-modal]').innerText);
  return page;
}

async function setValue(page, key, value) {
  const input = page.locator(`input[data-er-cfg="${key}"]`);
  await input.click();
  await input.fill(String(value));
  await input.press('Enter');
  await page.waitForFunction((sel) => { const row = document.querySelector(sel);
    return row && row.querySelector('.er-chip') && !row.querySelector('.er-chip.pending'); }, rowSel(key), { timeout: 30000 });
  await page.waitForTimeout(400);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  const context = await browser.newContext({ viewport: { width: 1500, height: 1100 } });
  const page = await context.newPage();
  const errors = H.watchErrors(page, BASE);

  // 1. both rows' Configuration, before: the driver's config records (value, range on hover of the input, default, writable)
  for (const [where, row] of Object.entries(RS)) {
    await openConfig(page, row);
    await page.fill('[data-d6-search]', 'color');
    await page.waitForTimeout(300);
    await shot(page, `${where}-config-before`);
    await measure(page, `${where}-config-before`, [['entity title', '.d6-name'], ['color.gain row', rowSel('color.gain')],
      ['Edit… button', '[data-er-start]'], ['settings count', '.d6-dim']]);
    facts[`${where}-before-gain`] = await valueOf(page, 'color.gain');
  }

  // 2. the overhead: Edit…, the confirm, gain 64 -> 40, read back
  await openConfig(page, RS.overhead);
  await page.fill('[data-d6-search]', 'color');
  await startEditing(page);
  await shot(page, 'overhead-edit-confirm');
  await measure(page, 'overhead-edit-confirm', [['confirm dialog', '[data-er-modal] .d6-modal-c'], ['Start editing', '[data-er-confirm="start"]']]);
  await page.click('[data-er-confirm="start"]');
  await page.waitForSelector('input[data-er-cfg="color.gain"]');
  await setValue(page, 'color.gain', 40);
  await shot(page, 'overhead-config-after-edit');
  await measure(page, 'overhead-config-after-edit', [['gain input (read back)', 'input[data-er-cfg="color.gain"]'],
    ['accepted chip', `${rowSel('color.gain')} .er-chip.ok`], ['editing bar (RAM)', '[data-er-ram]'], ['Reset all to defaults', '[data-er-defaults]']]);
  facts['overhead-after-gain'] = await valueOf(page, 'color.gain');

  // 3. the side camera did not move
  const side = await context.newPage();
  await openConfig(side, RS.side);
  await side.fill('[data-d6-search]', 'color');
  await side.waitForTimeout(300);
  await shot(side, 'side-config-after-edit');
  await measure(side, 'side-config-after-edit', [['side color.gain row', rowSel('color.gain')]]);
  facts['side-after-gain'] = await valueOf(side, 'color.gain');

  // 4. out of range: laser 400 mW is refused by the driver (ConfigRejected), the row keeps 150
  await page.fill('[data-d6-search]', 'laser');
  await page.waitForTimeout(300);
  await setValue(page, 'depth.laser_power', 400);
  await shot(page, 'overhead-out-of-range');
  await measure(page, 'overhead-out-of-range', [['rejected chip', `${rowSel('depth.laser_power')} .er-chip.bad`],
    ['laser input (kept)', 'input[data-er-cfg="depth.laser_power"]']]);
  facts['overhead-refused-message'] = await page.evaluate((s) => document.querySelector(s).textContent, `${rowSel('depth.laser_power')} .er-chip.bad`);

  // 5. reset one setting to its default, then all
  await page.fill('[data-d6-search]', '');
  await setValue(page, 'depth.laser_power', 300);
  await page.fill('[data-d6-search]', 'color');
  await page.waitForTimeout(300);
  await page.click(`${rowSel('color.gain')} [data-er-resetopen]`);
  await page.waitForSelector('[data-er-reset="default"]');
  await shot(page, 'overhead-reset-one-menu');
  await measure(page, 'overhead-reset-one-menu', [['Reset to the factory default', '[data-er-reset="default"]']]);
  await page.click('[data-er-reset="default"]');
  await page.waitForFunction(() => (document.querySelector('input[data-er-cfg="color.gain"]') || {}).value === '64', null, { timeout: 30000 });
  facts['overhead-after-reset-one'] = await valueOf(page, 'color.gain');
  await page.fill('[data-d6-search]', '');
  await page.waitForTimeout(300);
  await shot(page, 'overhead-before-reset-all');
  await measure(page, 'overhead-before-reset-all', [['Reset all to defaults', '[data-er-defaults]'], ['editing bar (RAM)', '[data-er-ram]']]);
  facts['bar-before-reset-all'] = await page.evaluate(() => document.querySelector('[data-er-ram]').innerText);
  await page.click('[data-er-defaults]');
  await page.waitForFunction(() => !document.querySelector('[data-er-defaults]'), null, { timeout: 30000 });
  await page.waitForTimeout(500);
  await page.fill('[data-d6-search]', 'laser');
  await page.waitForTimeout(300);
  await shot(page, 'overhead-after-reset-all');
  await measure(page, 'overhead-after-reset-all', [['laser input (default)', 'input[data-er-cfg="depth.laser_power"]'], ['editing bar (RAM)', '[data-er-ram]']]);
  facts['overhead-after-reset-all-laser'] = await valueOf(page, 'depth.laser_power');
  await page.click('[data-er-stop]');

  // 6. the gate: the overhead streams in the Command tab of a second window; a write from the Configuration tab is refused
  // WHY a second browser: a hidden tab stops its stream after 1 s (the console's lease, docs/command-v1.md), as it should; two
  // windows side by side is the case to prove
  const other = await chromium.launch({ executablePath: H.CHROME, headless: true });
  const command = await other.newPage({ viewport: { width: 1500, height: 1100 } });
  await H.open(command, BASE, RS.overhead);
  await H.goTab(command, 'command');
  await command.waitForFunction(() => /RealSense serial 042222070792/.test((document.querySelector('[data-cmd-term]') || {}).innerText || ''), null, { timeout: 90000 });
  const input = command.locator('.iocon-in-row input');
  await input.click();
  await input.fill('cam.start()');
  await input.press('Enter');
  await command.waitForFunction(() => [...document.querySelectorAll('img')].some((img) => img.naturalWidth > 0 && img.closest('[data-p-frame], .cam-frame')),
    null, { timeout: 60000 }).catch(() => console.log('  (no frame element matched; see the screenshot)'));
  await command.waitForTimeout(1500);
  await shot(command, 'overhead-command-started');
  await measure(command, 'overhead-command-started', [['frame', '[data-p-frame], .cam-frame'], ['STOP', '[data-cmd-stop]'],
    ['console input', '.iocon-in-row input']]);
  facts['command-streaming'] = await command.evaluate(() => document.body.innerText.includes('Streaming'));
  await openConfig(page, RS.overhead);
  await page.fill('[data-d6-search]', 'color.gain');
  await startEditing(page);
  await page.click('[data-er-confirm="start"]');
  await page.waitForSelector('input[data-er-cfg="color.gain"]');
  await setValue(page, 'color.gain', 30);
  await shot(page, 'overhead-refused-while-streaming');
  await measure(page, 'overhead-refused-while-streaming', [['rejected chip (camera held)', `${rowSel('color.gain')} .er-chip.bad`],
    ['gain input (kept)', 'input[data-er-cfg="color.gain"]']]);
  facts['refused-while-streaming'] = await page.evaluate((s) => document.querySelector(s).textContent, `${rowSel('color.gain')} .er-chip.bad`);
  await shot(command, 'overhead-command-while-refused');
  await command.click('[data-cmd-stop]').catch(() => {});
  await page.click('[data-er-stop]').catch(() => {});
  await other.close();

  fs.writeFileSync(path.join(OUT, 'measured.json'), JSON.stringify({ measured, facts }, null, 1));
  console.log(JSON.stringify(facts, null, 1));
  console.log(`page errors: ${JSON.stringify(errors.errors)}`);
  await browser.close();
})().catch((error) => { console.error(error); process.exit(1); });
