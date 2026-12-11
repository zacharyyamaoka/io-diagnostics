// The Developer view in the real page, headless Chrome, on a fake machine (tests/data/developer-fixture.json: tview and a python3 both
// holding the fdcanusb, a user not in dialout, a group added since login) with the real driver_moteus and driver_realsense registry
// entries (their robot-driver.toml files, read with tomllib). No plugin runs, nothing opens a device. Positions are getBoundingClientRect.
//
//   node /home/bam/io-diagnostics/tests/test_developer_page.js
//
// IO_DIAG_DEV_SHOTS=<dir> also writes the page in light and dark there (1440x900).
// Exits 1 on any failure.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const SHOTS = process.env.IO_DIAG_DEV_SHOTS || '';
const VIEWPORT = { width: 1440, height: 900 };
const DRIVERS = ['/home/bam/driver_moteus', '/home/bam/driver_realsense'].filter((dir) => fs.existsSync(path.join(dir, 'robot-driver.toml')));

function startMachineHost() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'developer-page-'));
  fs.mkdirSync(path.join(root, 'plugins'));
  const env = { ...process.env, IO_DIAGNOSTICS_STATE_DIR: path.join(root, 'state'), IO_DIAGNOSTICS_CONFIG_DIR: path.join(root, 'config'),
    IO_DIAGNOSTICS_DRIVER_ROOTS: DRIVERS.join(':') };
  delete env.VIRTUAL_ENV;
  const child = spawn('/home/bam/.local/bin/uv', ['run', '--frozen', '--project', H.ROOT, 'python', path.join(H.ROOT, 'io_diagnostics', 'cli.py'), 'serve',
    '--machine', path.join(H.ROOT, 'tests', 'data', 'developer-fixture.json'), '--plugins', path.join(root, 'plugins'), '--port', '0', '--no-udev'],
  { cwd: H.ROOT, env, detached: true, stdio: ['ignore', 'pipe', 'pipe'] });
  return new Promise((resolve, reject) => {
    let output = '';
    const timer = setTimeout(() => { stop(child); reject(new Error(`server did not start: ${output}`)); }, 60000);
    const onData = (chunk) => {
      output += chunk;
      const found = output.match(/IO diagnostics on (http:\/\/127\.0\.0\.1:\d+)\//);
      if (found) { clearTimeout(timer); resolve({ child, base: found[1] }); }
    };
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);
    child.on('exit', (code) => { clearTimeout(timer); reject(new Error(`server exited (${code}): ${output}`)); });
  });
}
const stop = (child) => { try { process.kill(-child.pid, 'SIGTERM'); } catch (_) { /* gone */ } };

// a panel's rows as text, in the order drawn; data-ui draws an empty cell as "—", read back as ''
const rowsOf = (page, panel) => page.evaluate((p) => [...document.querySelectorAll(`[data-panel="${p}"] tbody tr`)]
  .map((tr) => [...tr.querySelectorAll('td')].map((td) => (td.textContent.trim() === '—' ? '' : td.textContent.trim()))), panel);
const rect = (page, selector) => page.evaluate((s) => { const el = document.querySelector(s); if (!el) return null; const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom }; }, selector);

async function openDeveloper(page, base) {
  await page.goto(`${base}/dx/?go=developer`);
  await page.waitForSelector('[data-panel="permissions-ports"] tbody tr', { timeout: 40000 });
  await page.waitForTimeout(600);
}

// WCAG contrast of a cell's text against the first opaque background up its ancestors
const CONTRAST_JS = (selector) => {
  const el = document.querySelector(selector);
  const rgb = (text) => (text.match(/[\d.]+/g) || []).map(Number);
  const lum = ([r, g, b]) => { const c = [r, g, b].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
  let node = el, bg = null;
  while (node && node.nodeType === 1) { const c = rgb(getComputedStyle(node).backgroundColor); if (c.length >= 3 && (c.length < 4 || c[3] > 0.5)) { bg = c; break; } node = node.parentElement; }
  bg = bg || [255, 255, 255];
  const fg = rgb(getComputedStyle(el).color);
  const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x);
  return { ratio: (a + 0.05) / (b + 0.05), fg, bg };
};

(async () => {
  if (DRIVERS.length < 2) { console.log('SKIP: driver_moteus / driver_realsense not on this machine'); process.exit(0); }
  const server = await startMachineHost();
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  let code = 1;
  try {
    for (const scheme of ['light', 'dark']) {
      const context = await browser.newContext({ viewport: VIEWPORT, colorScheme: scheme });
      const page = await context.newPage();
      const errors = [];
      const writes = [];
      page.on('pageerror', (error) => errors.push(String(error)));
      page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
      page.on('request', (request) => { if (request.method() !== 'GET') writes.push(`${request.method()} ${request.url()}`); });
      const tag = `[${scheme}]`;

      if (scheme === 'light') {
        // the entry point on the classic page: the L1 ribbon's Developer button opens the view
        await page.goto(`${server.base}/`);
        await page.waitForSelector('.l1-ribbon [data-l1="developer"]', { timeout: 30000 });
        const button = await rect(page, '.l1-ribbon [data-l1="developer"]');
        check(`${tag} the classic ribbon has a Developer button on screen`, button && button.w > 0 && button.bottom <= VIEWPORT.height, button);
        await page.click('.l1-ribbon [data-l1="developer"]');
        await page.waitForURL(/\/dx\/\?go=developer/, { timeout: 15000 });
        await page.waitForSelector('[data-panel="permissions-ports"] tbody tr', { timeout: 40000 });
        check(`${tag} it opens /dx/?go=developer`, /\/dx\/\?go=developer/.test(page.url()), page.url());
      } else {
        await openDeveloper(page, server.base);
      }
      await page.waitForTimeout(600);
      const current = await page.evaluate(() => document.querySelector('#dx-rail').current);
      check(`${tag} the dx rail marks Developer`, current === 'developer', current);

      const summary = await page.textContent('.dx-dev-summary');
      check(`${tag} one summary line`, /drivers · \d+ devices, \d+ unclaimed · \d+ ports · \d+ need a look/.test(summary), summary);
      const you = await page.textContent('.dx-dev-you');
      check(`${tag} who "you" are, and the group added since login`, /You: bam/.test(you) && /log out and back in\): netdev/.test(you), you);

      const drivers = await rowsOf(page, 'driver-registry');
      const moteus = drivers.find((cells) => cells[1] === 'driver_moteus');
      check(`${tag} the registry lists moteus with its fdcanusb ids`, moteus && /usb:0483:5740/.test(moteus.join(' ')) && /fdcanusb/.test(moteus.join(' ')), moteus);

      const devices = await rowsOf(page, 'devices-now');
      check(`${tag} devices: problems first`, devices.length > 3 && devices[0][0].includes('warn') && devices[devices.length - 1][0] === '', devices.map((cells) => cells[0]));
      const adapter = devices.find((cells) => cells[1] === 'fdcanusb');
      check(`${tag} the fdcanusb: driver_moteus by vid:pid + product string (its robot-driver.toml), its two holders`, adapter && /driver_moteus · vid:pid \+ product string/.test(adapter[2]) && /7001 tview, 7002 python3/.test(adapter[2]), adapter);
      const webcam = devices.find((cells) => /C920e/.test(cells[1]));
      check(`${tag} the webcam: unclaimed and calm`, webcam && webcam[0] === '' && /^unclaimed/.test(webcam[2]), webcam);

      const ports = await rowsOf(page, 'permissions-ports');
      const acm = ports.find((cells) => cells[1] === '/dev/ttyACM0');
      check(`${tag} /dev/ttyACM0: opened by 2 processes, a problem`, acm && acm[0].includes('warn') && /opened by 2 processes/.test(acm[2]), acm);
      const usb0 = ports.find((cells) => cells[1] === '/dev/ttyUSB0');
      check(`${tag} /dev/ttyUSB0: you can't open it, add bam to dialout`, usb0 && /add bam to dialout/.test(usb0[2]), usb0);
      const video0 = ports.find((cells) => cells[1] === '/dev/video0');
      check(`${tag} /dev/video0: calm, you may open it through video`, video0 && video0[0] === '' && /group video/.test(video0[2]), video0);

      // layout: three panels stacked full width inside the window, no sideways page scroll
      const panels = await page.evaluate(() => ['driver-registry', 'devices-now', 'permissions-ports'].map((name) => {
        const r = document.querySelector(`[data-panel="${name}"]`).getBoundingClientRect(); return { name, x: r.x, y: r.y, right: r.right, bottom: r.bottom, w: r.width }; }));
      const stacked = panels.every((p, i) => i === 0 || p.y >= panels[i - 1].bottom - 1);
      const inside = panels.every((p) => p.x >= 48 && p.right <= VIEWPORT.width + 1 && p.w > 900);
      check(`${tag} the three tables stack, each wide and inside the window`, stacked && inside, panels);
      const sideways = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      check(`${tag} no sideways page scroll`, sideways <= 0, sideways);

      // detail on demand: a row opens beside the tables, with how its claim matched and why
      await page.click('[data-panel="devices-now"] tbody tr');
      await page.waitForSelector('.dv-open-rec', { timeout: 8000 });
      await page.waitForTimeout(400);
      const opened = await page.evaluate(() => { const el = [...document.querySelectorAll('.dv-open-rec')].find((x) => x.getBoundingClientRect().width > 0); return el ? { text: el.textContent, w: el.getBoundingClientRect().width } : null; });
      check(`${tag} a row opens with its reason`, opened && opened.w > 300 && /vid:pid \+ product string/.test(opened.text) && /opened by 2 processes/.test(opened.text), opened && opened.w);

      const contrast = await page.evaluate(CONTRAST_JS, '[data-panel="devices-now"] tbody tr td:nth-child(3)');
      check(`${tag} table text legible (contrast >= 4.5)`, contrast.ratio >= 4.5, contrast);
      const mode = await page.evaluate(() => document.documentElement.dataset.mode);
      check(`${tag} the page follows the colour scheme`, mode === scheme, mode);

      if (SHOTS) {
        fs.mkdirSync(SHOTS, { recursive: true });
        await page.screenshot({ path: path.join(SHOTS, `developer-open-row-${scheme}.png`) });
        await page.keyboard.press('Escape');
        await page.waitForTimeout(300);
        const hide = await page.$('#dx-timeline [data-tl="hide"]');
        if (hide && await hide.isVisible()) await hide.click();
        await page.waitForTimeout(300);
        await page.screenshot({ path: path.join(SHOTS, `developer-${scheme}.png`) });
      }
      check(`${tag} the page only reads (GET)`, writes.length === 0, writes);
      check(`${tag} no page errors`, errors.length === 0, errors);
      await context.close();
    }
    code = H.summary();
  } catch (error) {
    console.error(error);
  } finally {
    await browser.close();
    stop(server.child);
  }
  process.exit(code);
})();
