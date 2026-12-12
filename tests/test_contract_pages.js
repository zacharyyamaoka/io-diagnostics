// Contract pages in the real page (docs/contract-pages.md): the Computer and each of its parts as their own entities, each drawn
// with ITS OWN robot_models contract's page (COMPUTE, CPU, MEMORY, GPU, FAN, DISK, NETWORK_INTERFACE) by ONE renderer per panel
// kind (detail/contract-page.js); the Parts roll-up; USB bandwidth on RobotDx's own OS bus row; and the same renderer drawing a
// servo (SERVO) and an RGBD camera (CAMERA_RGBD, with a Custom panel no plugin draws) from fixture readings.
//
//   node tests/test_contract_pages.js      (fixture F1 + tests/fixtures/plugins-contract-pages; the computer plugin replays its
//                                           recording: no machine read, no hardware, never :8820-8822)
// IO_DIAG_SHOTS=<dir> also saves the screenshots there.
// IO_DIAG_DRIVER_COMPUTER=<driver_computer checkout> (default /home/bam/driver_computer) and IO_DIAG_DRIVER_PYTHON=<a python that
// imports driver_computer> run another checkout of the driver (a branch under review) instead of `uv run` in the main one.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const SOURCE = path.join(H.ROOT, 'tests', 'fixtures', 'plugins-contract-pages');
const SERVO = 'host/usb1/port-1-3/usb-1-3/can/11';
const SHOTS = process.env.IO_DIAG_SHOTS || '';
const DRIVER = '/home/bam/driver_computer';
const PARTS = ['cpu-0', 'memory-0', 'gpu-0000-01-00-0', 'fan-it8689-fan1', 'fan-it8689-fan2', 'fan-it8689-fan3', 'disk-nvme0n1', 'disk-sdb',
  'net-enp6s0', 'net-wlp5s0'];

// a scratch copy of the fixture plugins, with the computer declaration pointed at the driver checkout under test
function pluginDir(root) {
  const dir = path.join(root, 'plugins');
  fs.mkdirSync(dir, { recursive: true });
  for (const name of fs.readdirSync(SOURCE)) fs.copyFileSync(path.join(SOURCE, name), path.join(dir, name));
  const driver = process.env.IO_DIAG_DRIVER_COMPUTER || DRIVER;
  let text = fs.readFileSync(path.join(SOURCE, 'computer.toml'), 'utf8').split(DRIVER).join(driver);
  if (process.env.IO_DIAG_DRIVER_PYTHON) {
    text = text.replace(`"uv", "run", "--quiet", "--project", "${driver}", "python"`, JSON.stringify(process.env.IO_DIAG_DRIVER_PYTHON));
  }
  fs.writeFileSync(path.join(dir, 'computer.toml'), text);
  return dir;
}

(async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'contract-pages-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: pluginDir(root) });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  // WHY d6 pinned (docs/peps/0023): this suite measures d6's own State / Configuration (contract blocks, flat rows, the Edit… form);
  // the default is d7 now (tests/test_state_config_splice.js), and d6 stays a pick in the Prototype picker. No assertion changed.
  require('./pin_layout').pinDetailLayout(browser, 'd6');
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  const tabsOf = (page) => page.$$eval('.d6-tab', (els) => els.map((el) => el.textContent.replace(/\d+$/, '').trim()));
  // the headed blocks the shown tab stacks (docs/peps/0017: a contract page's Sections are blocks, never tabs of their own)
  const blocksOf = (page) => page.$$eval('[data-d6-panel] .d6-blk-h', (els) => els.map((el) => el.textContent.trim()));
  const FIVE = 'Diagnostics,State,Configuration,Log,Utilities';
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

    // ---- the Computer: its own COMPUTE page, the roll-up, its parts flat beside the OS bus rows ----------------------
    await H.open(page, base, 'host');
    const tabs = await tabsOf(page);
    check('the Computer has the same five tabs as every part', tabs.join() === FIVE, tabs.join());
    const diag = await page.textContent('.d6-panel');
    check('Diagnostics rolls the parts up on the Computer: Parts names the fan alarm', /Parts/.test(diag) && /1 of \d+ parts not OK: it8689 fan2 \(warn\)/.test(diag), diag.slice(0, 400));
    await shot(page, 'computer-diagnostics-rollup.png');
    await H.goTab(page, 'state');
    const stateBlocks = await blocksOf(page);
    check('State stacks COMPUTE\'s state sections, then the driver\'s Processes, as headed blocks', stateBlocks.join() === 'Overview,Clock,Filesystems,Processes', stateBlocks.join());
    check('State has a jump list to its blocks', (await page.$$eval('[data-d6-jumplist] [data-d6-goto]', (els) => els.map((el) => el.textContent))).join() === stateBlocks.join());
    await H.goTab(page, 'config');
    const configBlocks = await blocksOf(page);
    check('the Settings section (settings forms only) is a block of Configuration, above its own rows', configBlocks.join() === 'Settings,Configuration', configBlocks.join());
    await H.goTab(page, 'state');
    const overview = await page.$$eval('[data-cp-kind="values"] tr', (rows) => rows.map((r) => r.textContent));
    check('Overview shows the host and uptime as a duration', overview.some((t) => /bam-GPU/.test(t)) && overview.some((t) => /uptime.*h/.test(t)), overview.join(' | '));
    check('no page lists another entity (the children panel is gone)', (await page.$$('[data-cp-kind="children"]')).length === 0);
    await shot(page, 'computer-overview.png');

    const state = await H.getJson(base, '/api/v1/state');
    const host = state.tree;
    const parts = host.children.filter((c) => c.kind === 'part');
    check('each part sits flat under the Computer', parts.map((c) => c.path.replace('host/', '')).sort().join() === [...PARTS].sort().join(), parts.map((c) => c.path).join());
    check('no part nests another part', parts.every((c) => !c.children.length), parts.filter((c) => c.children.length).map((c) => c.path).join());
    const levels = parts.map((c) => [c.path, c.level || (c.own && c.own.level) || '']);
    check('every part row has a level', levels.every(([, level]) => level), JSON.stringify(levels.filter(([, l]) => !l)));
    const every = [];
    const walk = (node) => { every.push(node); node.children.forEach(walk); };
    walk(host);
    const usb1 = every.filter((n) => n.path.split('/').pop() === 'usb1');
    check('exactly one usb1 row: the OS bus, no second USB part', usb1.length === 1 && usb1[0].path === 'host/usb1', usb1.map((n) => n.path).join());
    const grouping = every.map((n) => n.path).filter((p) => /\/(usb_buses|gpus|fans|disks|networks)(\/|$)/.test(p));
    check('no "USB buses" / "GPUs" grouping rows any more', grouping.length === 0, grouping.join());
    const bus = await H.getJson(base, '/api/v1/node?path=host%2Fusb1');
    check('usb1: USB Bandwidth lands on the OS bus row host/usb1', (bus.checks || []).some((c) => c.name === 'usb1: USB Bandwidth'), (bus.checks || []).map((c) => c.name).join());

    // ---- each part drawn with its own contract page ----------------------------------------------------------------
    const pageIds = {};
    for (const part of PARTS) pageIds[part] = ((await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(`host/${part}`)}`)).contract_page || {}).id;
    const wanted = { 'cpu-0': 'cpu', 'memory-0': 'memory', 'gpu-0000-01-00-0': 'gpu', 'fan-it8689-fan2': 'fan', 'disk-nvme0n1': 'disk', 'net-enp6s0': 'network_interface' };
    check('each part is drawn with its own contract page', Object.entries(wanted).every(([part, id]) => pageIds[part] === id), JSON.stringify(pageIds));

    await H.open(page, base, 'host/fan-it8689-fan2', 'state');
    await page.waitForTimeout(1500);
    const fanTabs = await tabsOf(page);
    check('the fan page has the same five tabs, its Fan section a State block', fanTabs.join() === FIVE && (await blocksOf(page)).includes('Fan'), `${fanTabs.join()} / ${(await blocksOf(page)).join()}`);
    const fanNow = await page.$$eval('[data-cp-page="fan"] [data-cp-kind="values"] tr', (rows) => rows.map((r) => [...r.cells].map((c) => c.innerText.trim()).filter(Boolean).join(' ')));
    check('the fan page shows its speed, its drive and the chip alarm', ['0 rpm', '50.2 %', 'alarm yes'].every((t) => fanNow.join('|').includes(t)), fanNow.join('|'));
    await shot(page, 'fan-part-page.png');
    await H.open(page, base, 'host/cpu-0', 'state');
    await page.waitForTimeout(2500);
    const lines = await page.$$eval('[data-cp-page="cpu"] [data-cp-kind="plot"] svg path', (paths) => paths.length);
    check('the CPU page plots one line per core from the reading history', lines >= 24, String(lines));
    const units = await page.$$eval('.cp-axis', (axes) => axes.map((a) => a.textContent));
    check('frequencies are shown in GHz and temperatures in °C (stored Hz, degC)', units.some((t) => /GHz/.test(t)) && units.some((t) => /°C/.test(t)), units.join(' | '));
    await H.open(page, base, 'host/gpu-0000-01-00-0', 'state');
    await page.waitForTimeout(2000);
    const gpu = await page.textContent('.d6-panel');
    check('the GPU page is the GPU contract\'s page: heat and power, memory in GiB', Boolean(await page.$('[data-cp-page="gpu"]')) && /Heat and power/.test(gpu) && /GiB/.test(gpu) && /RTX 4080/.test(gpu), gpu.slice(0, 300));
    check('the GPU page names its own contract (gpu), not the Computer\'s', /contract gpu\b/.test(gpu) && !/contract compute/.test(gpu), gpu.slice(0, 120));
    await shot(page, 'gpu-part-page.png');
    await H.open(page, base, 'host/memory-0', 'state');
    await page.waitForTimeout(1500);
    const memory = await page.textContent('.d6-panel');
    check('the Memory page shows total and used in GiB', Boolean(await page.$('[data-cp-page="memory"]')) && /total/.test(memory) && /GiB/.test(memory), memory.slice(0, 300));
    check('a header stamp reads as a time, never a duration', /stamp\s*20\d\d-\d\d-\d\d \d\d:\d\d:\d\d/.test(memory) && !/stamp\s*\d+ d /.test(memory), (memory.match(/stamp.{0,30}/) || [''])[0]);
    await shot(page, 'memory-part-page.png');
    await H.open(page, base, 'host/disk-nvme0n1', 'state');
    await page.waitForTimeout(1500);
    const disk = await page.textContent('.d6-panel');
    check('the disk page shows its traffic and temperature', Boolean(await page.$('[data-cp-page="disk"]')) && /Traffic/.test(disk) && /°C/.test(disk), disk.slice(0, 300));
    await shot(page, 'disk-part-page.png');

    // ---- the same renderer on SERVO and CAMERA_RGBD -----------------------------------------------------------------
    await H.open(page, base, SERVO, 'state');
    await page.waitForTimeout(2000);
    const servoTabs = await tabsOf(page);
    check('the servo page has the same five tabs, SERVO\'s State section a block of State', servoTabs.join() === FIVE && (await blocksOf(page)).join() === 'State', `${servoTabs.join()} / ${(await blocksOf(page)).join()}`);
    const servoText = await page.textContent('.d6-panel');
    check('the servo links to its joint and shows its position in degrees (stored rad)', /joint j2/.test(servoText) && /°/.test(servoText) && !/\brad\b/.test(servoText), servoText.slice(0, 300));
    const motion = await page.$$eval('[data-cp-kind="plot"] svg path', (paths) => paths.length);
    check('the servo Motion plot draws from its readings', motion >= 1, String(motion));
    await shot(page, 'servo-fixture-page.png');
    await H.goTab(page, 'utilities');
    check('SERVO\'s Command section is not drawn in Utilities: its "Open Command Panel" launcher is', !(await page.$('.d6-panel [data-cp-kind="command_form"]')) && Boolean(await page.$('[data-d6-launcher="command"]')));
    const panel = await H.openCommandPanel(page);
    const command = await panel.textContent('main');
    await panel.close();
    check('the Command Panel\'s form is generated from the command type and marked as moving hardware', /generated from the command type/.test(command) && /makes hardware move/.test(command) && /position/.test(command), command.slice(0, 300));
    await H.open(page, base, H.CAMERA, 'stream');
    await page.waitForTimeout(1000);
    const cameraTabs = await tabsOf(page);
    check('the camera page has the same five tabs', cameraTabs.join() === FIVE, cameraTabs.join());
    check('an old ?page= naming a section tab opens State', (await H.tabOf(page)) === 'state', await H.tabOf(page));
    const cameraBlocks = await blocksOf(page);
    check('the camera\'s Stream and Frame sections are State blocks; Gimbal (a Custom panel only, no plugin) draws no empty block', cameraBlocks.join() === 'Stream,Frame', cameraBlocks.join());
    const streams = await page.$$eval('[data-cp-kind="stream"]', (els) => els.length);
    check('the camera Stream section draws its colour and depth streams', streams === 2, String(streams));
    await H.goTab(page, 'config');
    check('the camera\'s Settings section is a block of Configuration', (await blocksOf(page)).join() === 'Settings,Configuration', (await blocksOf(page)).join());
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
