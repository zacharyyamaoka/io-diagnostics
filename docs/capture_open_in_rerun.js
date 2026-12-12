// Captures for reports/open-in-rerun-2026-12-11.html: on a REAL RobotDx host (real devices, read-only), each device's page, a click on
// "Open in Rerun", and the Rerun view it opens. Headless Chrome; the host runs with IO_DIAGNOSTICS_RERUN_OPEN=web so the page opens
// the same view in Rerun's web viewer (a tab this script screenshots) instead of a native window, and nothing takes focus.
//
//   node /home/bam/bam_ws/src/core/io-monitor/docs/capture_open_in_rerun.js http://127.0.0.1:8853 <out dir> [row ...]
//
// Rows default to every USB device the host shows whose deployment buttons answer. One short video of the first row's flow
// (page -> click -> Rerun) is recorded as hero.webm.
'use strict';

const fs = require('fs');
const path = require('path');
const H = require('../tests/entity_harness');
const { chromium } = require(H.PLAYWRIGHT);

const [base, out, ...rows] = process.argv.slice(2);
const SETTLE_MS = Number(process.env.RERUN_SETTLE_MS || 12000);

async function deviceRows() {
  const state = await H.getJson(base, '/api/v1/state');
  const found = [];
  const walk = (node) => {
    if (/^usb:/.test(node.hardware_id || '') && /\/usb-[\d.-]+$/.test(node.path)) found.push(node.path);
    (node.children || []).forEach(walk);
  };
  walk(state.tree);
  const keep = [];
  for (const row of found) {
    const info = await H.getJson(base, `/api/v1/deployments?path=${encodeURIComponent(row)}`);
    if (info && info.device && info.exit !== 2 && info.state !== 'refused') keep.push(row);
  }
  return keep;
}

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const targets = rows.length ? rows : await deviceRows();
  console.log(JSON.stringify({ rows: targets }));
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true,
    args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--enable-webgl'] });
  const results = [];
  try {
    for (const [index, row] of targets.entries()) {
      const slug = row.split('/').pop();
      const hero = index === 0;
      const context = await browser.newContext({ viewport: { width: 1400, height: 860 }, colorScheme: 'light',
        ...(hero ? { recordVideo: { dir: path.join(out, 'video'), size: { width: 1400, height: 860 } } } : {}) });
      const page = await context.newPage();
      await H.open(page, base, row, 'diagnostics');
      await page.waitForSelector('.d6-line [data-owner-verb="rerun"]', { timeout: 20000 });
      await page.waitForTimeout(800);
      await page.screenshot({ path: path.join(out, `${slug}-page.png`), clip: { x: 0, y: 0, width: 1400, height: 300 } });
      const disabled = await page.$eval('.d6-line [data-owner-verb="rerun"]', (el) => ({ disabled: el.disabled, title: el.title }));
      if (disabled.disabled) {
        results.push({ row, slug, disabled: true, why: disabled.title });
        await context.close();
        continue;
      }
      const opened = context.waitForEvent('page', { timeout: 60000 }).catch(() => null);
      const answered = page.waitForResponse((r) => r.url().endsWith('/api/v1/deployments/rerun'), { timeout: 60000 }).catch(() => null);
      await page.click('.d6-line [data-owner-verb="rerun"]');
      const response = await answered;
      const answer = response ? await response.json() : null;
      const tab = await opened;
      await page.waitForTimeout(600);
      await page.screenshot({ path: path.join(out, `${slug}-clicked.png`), clip: { x: 0, y: 0, width: 1400, height: 300 } });
      let shot = null;
      if (tab) {
        await tab.setViewportSize({ width: 1400, height: 860 });
        await tab.waitForTimeout(SETTLE_MS);
        await tab.screenshot({ path: path.join(out, `${slug}-rerun-live.png`) });
        // WHY pause before the still: headless Chrome draws with a software rasterizer, and a live JPEG stream keeps the newest frame
        // decoding (a spinner); paused, the frame under the cursor finishes. The native viewer has no such lag.
        await tab.mouse.click(700, 400);
        await tab.keyboard.press('Space');
        await tab.waitForTimeout(8000);
        shot = path.join(out, `${slug}-rerun.png`);
        await tab.screenshot({ path: shot });
        if (hero) {
          await page.bringToFront();
          await page.waitForTimeout(300);
          await tab.bringToFront();
          await tab.waitForTimeout(2500);
        }
      }
      results.push({ row, slug, answer, rerun: shot });
      await context.close();
      if (hero) {
        const video = fs.readdirSync(path.join(out, 'video')).filter((name) => name.endsWith('.webm')).map((name) => path.join(out, 'video', name));
        console.log(JSON.stringify({ video }));
      }
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(out, 'captures.json'), JSON.stringify(results, null, 2));
  console.log(JSON.stringify(results, null, 2));
})().catch((error) => { console.error(error); process.exit(1); });
