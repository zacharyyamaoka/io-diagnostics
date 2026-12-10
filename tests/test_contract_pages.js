// Contract pages in the real page (docs/contract-pages.md): the Computer as a nested tree drawn from robot_models COMPUTE's page
// by ONE renderer per panel kind (detail/contract-page.js), its Parts roll-up, a fan and a CPU child page, and the same renderer
// drawing a servo (SERVO) and an RGBD camera (CAMERA_RGBD, with a Custom panel no plugin draws) from fixture readings.
//
//   node tests/test_contract_pages.js      (fixture F1 + tests/fixtures/plugins-contract-pages; the computer plugin replays its
//                                           recording: no machine read, no hardware, never :8820-8822)
// IO_DIAG_SHOTS=<dir> also saves the screenshots there.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const PLUGINS = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-contract-pages');
const SERVO = 'host/usb1/port-1-3/usb-1-3/can/11';
const SHOTS = process.env.IO_DIAG_SHOTS || '';

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'contract-pages-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: PLUGINS });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  try {
    const { base } = server;
    const ready = await H.waitFor(async () => {
      const host = await H.getJson(base, '/api/v1/node?path=host');
      const servo = await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(SERVO)}`).catch(() => ({}));
      return host.contract_page && servo.contract_page;
    }, 90000, 500);
    check('the computer and the servo fixture report readings', Boolean(ready));
    await H.wait(11000); // a few follow ticks and two servo diagnoses: the plots have points
    const context = await H.newContext(browser, 'light');
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);

    // ---- the Computer: tabs from COMPUTE's page, the roll-up, nested parts ------------------------------------------
    await H.open(page, base, 'host');
    const tabs = await page.$$eval('.d6-tab', (els) => els.map((el) => el.textContent.replace(/\d+$/, '').trim()));
    check('the Computer has one tab per COMPUTE section after Diagnostics', tabs.slice(0, 11).join() === 'Diagnostics,Overview,CPU,Memory,GPUs,Fans,Disks,Network,Clock,USB,Settings', tabs.join());
    check('the contract page replaces the State tab, the driver tab stays', !tabs.includes('State') && tabs.includes('Processes'), tabs.join());
    const diag = await page.textContent('.d6-panel');
    check('Diagnostics rolls the parts up on the Computer: Parts names the fan alarm', /Parts/.test(diag) && /1 of \d+ parts not OK: Fans \(warn\)/.test(diag), diag.slice(0, 400));
    await shot(page, 'computer-diagnostics-rollup.png');
    await H.goTab(page, 'page-0');
    const overview = await page.$$eval('[data-cp-kind="values"] tr', (rows) => rows.map((r) => r.textContent));
    check('Overview shows the host, uptime as a duration and memory in GiB', overview.some((t) => /host\s*bam-GPU/.test(t)) && overview.some((t) => /uptime.*h/.test(t)) && overview.some((t) => /memory.*GiB/.test(t)), overview.join(' | '));
    await shot(page, 'computer-overview.png');
    await H.goTab(page, 'page-4');
    const fans = await page.$$eval('[data-cp-kind="children"] tr[data-go]', (rows) => rows.map((r) => r.dataset.go));
    check('the Fans tab lists each fan as a child entry linking to its own page', fans.join() === 'host/fans/it8689-fan1,host/fans/it8689-fan2,host/fans/it8689-sys-fan2', fans.join());
    const tree = await H.getJson(base, '/api/v1/state');
    const host = tree.tree;
    const parts = host.children.filter((c) => c.kind === 'part').map((c) => c.path.replace('host/', ''));
    check('the tree nests the parts under the Computer', parts.join() === 'cpu,memory,gpus,fans,disks,networks,clock,usb_buses', parts.join());

    // ---- a fan's page (one child) and the CPU's (a section re-rooted), plotted live ---------------------------------
    await page.click('[data-go="host/fans/it8689-fan2"]');
    await page.waitForFunction(() => S.node && S.node.node.path === 'host/fans/it8689-fan2', null, { timeout: 15000 });
    await page.waitForTimeout(400);
    const fanTabs = await page.$$eval('.d6-tab', (els) => els.map((el) => el.textContent.trim()));
    if (!fanTabs.includes('Fan')) check('the fan page has its Fan tab', false, fanTabs.join());
    await H.goTab(page, 'page-0');
    await page.waitForTimeout(1500);
    const fanNow = await page.$$eval('[data-cp-kind="values"] tr', (rows) => rows.map((r) => [...r.cells].map((c) => c.innerText.trim()).filter(Boolean).join(' ')));
    check('the fan page shows its speed, its drive and the chip alarm', fanNow.join('|') === 'speed 0 rpm|duty 50.2 %|alarm yes', fanNow.join('|'));
    await shot(page, 'fan-child-page.png');
    await H.open(page, base, 'host/cpu', 'page-0');
    await page.waitForTimeout(2500);
    const lines = await page.$$eval('[data-cp-kind="plot"] svg path', (paths) => paths.length);
    check('the CPU page plots one line per core from the reading history', lines >= 24, String(lines));
    const units = await page.$$eval('.cp-axis', (axes) => axes.map((a) => a.textContent));
    check('frequencies are shown in GHz and temperatures in °C (stored Hz, degC)', units.some((t) => /GHz/.test(t)) && units.some((t) => /°C/.test(t)), units.join(' | '));
    await H.open(page, base, 'host/gpus/nvidia-geforce-rtx-4080-super', 'page-0');
    await page.waitForTimeout(2000);
    const gpu = await page.textContent('.d6-panel');
    check('the GPU page fills: load, heat and power, memory in GiB, PCI bus', /Heat and power/.test(gpu) && /GiB/.test(gpu) && /00000000:01:00\.0/.test(gpu), gpu.slice(0, 300));
    await shot(page, 'gpu-child-page.png');

    // ---- the same renderer on SERVO and CAMERA_RGBD -----------------------------------------------------------------
    await H.open(page, base, SERVO, 'page-0');
    await page.waitForTimeout(2000);
    const servoTabs = await page.$$eval('.d6-tab', (els) => els.map((el) => el.textContent.replace(/\d+$/, '').trim()));
    check('the servo page has SERVO\'s State, Command and Settings tabs', ['State', 'Command', 'Settings'].every((t) => servoTabs.includes(t)), servoTabs.join());
    const servoText = await page.textContent('.d6-panel');
    check('the servo links to its joint and shows its position in degrees (stored rad)', /joint j2/.test(servoText) && /°/.test(servoText) && !/\brad\b/.test(servoText), servoText.slice(0, 300));
    const motion = await page.$$eval('[data-cp-kind="plot"] svg path', (paths) => paths.length);
    check('the servo Motion plot draws from its readings', motion >= 1, String(motion));
    await shot(page, 'servo-fixture-page.png');
    await H.goTab(page, 'page-1');
    const command = await page.textContent('.d6-panel');
    check('the Command tab is generated from the command type and marked as moving hardware', /generated from the command type/.test(command) && /makes hardware move/.test(command) && /position/.test(command), command.slice(0, 300));
    await H.open(page, base, H.CAMERA, 'page-0');
    await page.waitForTimeout(1000);
    const cameraTabs = await page.$$eval('.d6-tab', (els) => els.map((el) => el.textContent.trim()));
    check('the camera page keeps every standard section and the part\'s added Gimbal section', ['Stream', 'Frame', 'Settings', 'Gimbal'].every((t) => cameraTabs.includes(t)), cameraTabs.join());
    const streams = await page.$$eval('[data-cp-kind="stream"]', (els) => els.length);
    check('the camera Stream section draws its colour and depth streams', streams === 2, String(streams));
    await H.goTab(page, `page-${cameraTabs.filter((t) => !['Diagnostics', 'Configuration', 'Log', 'Utilities'].includes(t)).indexOf('Gimbal')}`);
    const custom = await page.$$eval('[data-cp-kind="custom"]', (els) => els.length);
    check('a Custom panel whose plugin RobotDx lacks is skipped, never drawn half', custom === 0, String(custom));
    check('no page errors', watch.errors.length === 0, watch.errors.join(' | '));
    await context.close();
  } finally {
    await browser.close();
    H.stopServer(server.child);
  }
  H.summary();
})().catch((error) => { console.error(error); process.exit(1); });
