// Three new parts in the real page (lane three-parts, 2026-12-10, hardware off), on fixture F1's Computer:
//   - the Hikrobot line-scan camera, the CHNSpec hyperspectral camera and the workcell lamps are each their own row under the Computer;
//   - each row's contract page id is the driver's (cameras camera/rgb, camera/hyperspectral; the lamps switch/light, robot_drivers' SWITCH_LIGHT);
//   - each row has the same five tabs as every part (docs/peps/0017), its contract page's sections headed blocks inside them
//     (cameras: Stream, Frame in State, Settings in Configuration; lamps: State in State, Command in Utilities, Settings in Configuration);
//   - every block draws its panels, key elements MEASURED (visible, non-zero, inside the viewport, not covered), not just present;
//   - the lamps' three acts are on their Utilities, and each camera's "open" check says it is the firmware twin.
//
//   node tests/test_three_parts_pages.js                     replays tests/fixtures/plugins-three-parts (no driver installed)
// IO_DIAG_THREE_PARTS_PLUGINS=<dir> runs another plugin directory instead (a copy of the shipped plugins.d/driver_*.toml: the real
// drivers on their twins; run it behind the device-free sandbox). IO_DIAG_PORT=<port> serves on that port; IO_DIAG_SHOTS=<dir> saves
// the screenshots and measured.json there. Nothing here opens a port: the plugins are a replay or the drivers' firmware twins.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const PLUGINS = process.env.IO_DIAG_THREE_PARTS_PLUGINS || path.join(H.ROOT, 'tests', 'fixtures', 'plugins-three-parts');
const SHOTS = process.env.IO_DIAG_SHOTS || '';
const MEASURED = [];
const PARTS = [
  { name: 'hikrobot', page: 'camera/rgb', row: 'host/hikrobot-DA8996127', tabs: ['Stream', 'Frame', 'Settings'], label: /MV-CL043-A1GC/,
    settings: ['exposure time', 'gain'], filled: { 'exposure time': /^5\.00e-5$/, gain: /^0$/ }, panels: { Stream: 'stream', Frame: 'values', Settings: 'settings_form' } },
  { name: 'chnspec', page: 'camera/hyperspectral', row: 'host/chnspec-FSP261001', tabs: ['Stream', 'Frame', 'Settings'], label: /FS-19S/,
    settings: ['exposure time', 'gain'], filled: { 'exposure time': /^1\.00e-4$/, gain: /^6\.02$/ }, panels: { Stream: 'stream', Frame: 'values', Settings: 'settings_form' } },
  { name: 'lamps', page: 'switch/light', row: 'host/lamps', tabs: ['State', 'Command', 'Settings'], label: /lamps/i,
    settings: ['watchdog timeout'], filled: { 'watchdog timeout': /^0$/ }, panels: { State: 'values', Command: 'command_form', Settings: 'settings_form' } },
];

// visible, non-zero size, inside the viewport, and the element itself (or a child) is what is on top at its centre
async function measure(page, selector, what) {
  const box = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    el.scrollIntoView({ block: 'nearest' });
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
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'three-parts-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: PLUGINS, args: process.env.IO_DIAG_PORT ? ['--port', process.env.IO_DIAG_PORT] : [] });
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  // WHY d6 pinned (docs/peps/0023): this suite measures d6's own State / Configuration (contract blocks, flat rows, the Edit… form);
  // the default is d7 now (tests/test_state_config_splice.js), and d6 stays a pick in the Prototype picker. No assertion changed.
  require('./pin_layout').pinDetailLayout(browser, 'd6');
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: false }); } };
  try {
    const { base } = server;
    console.log(`serving ${base} with ${PLUGINS}`);
    const node = (p) => H.getJson(base, `/api/v1/node?path=${encodeURIComponent(p)}`).catch(() => ({}));
    const ready = await H.waitFor(async () => {
      for (const part of PARTS) if (!(await node(part.row)).contract_page) return false;
      return true;
    }, 120000, 500);
    check('the three plugins report their parts, each with its contract page', Boolean(ready));

    const context = await H.newContext(browser, 'light');
    const page = await context.newPage();
    const watch = H.watchErrors(page, base);

    for (const part of PARTS) {
      const api = await node(part.row);
      check(`${part.name}: its own row via the Computer`, (api.entity || {}).via === 'host', JSON.stringify(api.entity || {}).slice(0, 200));
      check(`${part.name}: its contract page is ${part.page}`, ((api.contract_page || {}).id) === part.page, JSON.stringify((api.contract_page || {}).id));
      await H.open(page, base, part.row);
      await page.waitForTimeout(600);
      // the row, in the tree under the Computer
      const label = await page.$eval(`[data-t6-path="${part.row}"]`, (el) => el.innerText.trim().split('\n')[0]).catch(() => '');
      check(`${part.name}: the tree draws its row`, part.label.test(label), label);
      await measure(page, `[data-t6-path="${part.row}"]`, `${part.name}: tree row`);
      const tabs = await page.$$eval('[data-d6-tab]', (els) => els.map((el) => el.dataset.d6Tab));
      check(`${part.name}: the same five tabs as every part`, tabs.join() === 'diagnostics,state,config,log,utilities', JSON.stringify(tabs));
      for (const title of part.tabs) {
        const kind = part.panels[title];
        // a section of settings forms is Configuration's block, of command forms Utilities', anything else State's
        if (kind === 'command_form') {
          // a command-form Section is on the Command Panel, opened from Utilities' launcher (docs/peps/0017), never inline
          await H.goTab(page, 'utilities');
          check(`${part.name} ${title}: Utilities has the "Open Command Panel" launcher, no inline form`, Boolean(await page.$('[data-d6-launcher="command"]')) && !(await page.$('.d6-panel [data-cp-kind="command_form"]')));
          const panel = await H.openCommandPanel(page);
          check(`${part.name} ${title}: the Command Panel draws its ${kind} panel`, Boolean(await panel.$(`[data-cp-kind="${kind}"]`)));
          await measure(panel, `[data-cp-kind="${kind}"]`, `${part.name} ${title}: ${kind} panel`);
          await shot(panel, `${part.name}-${title.toLowerCase()}.png`);
          await panel.close();
          continue;
        }
        const tab = kind === 'settings_form' ? 'config' : 'state';
        await H.goTab(page, tab);
        await page.waitForTimeout(700);
        const blocks = await page.$$eval('.d6-panel .d6-blk-h', (els) => els.map((el) => el.textContent.trim()));
        check(`${part.name} ${title}: a headed block of ${tab}`, blocks.includes(title), JSON.stringify(blocks));
        const block = await page.$$eval('.d6-panel [data-d6-block]', (els, t) => (els.find((el) => el.querySelector('.d6-blk-h').textContent.trim() === t) || { dataset: {} }).dataset.d6Block, title);
        const selector = `.d6-panel [data-d6-block="${block}"] [data-cp-kind="${kind}"]`;
        check(`${part.name} ${title}: draws its ${kind} panel`, Boolean(await page.$(selector)));
        await measure(page, selector, `${part.name} ${title}: ${kind} panel`);
        if (kind === 'settings_form') {
          const fields = await page.$$eval(`${selector} .cp-frow span:first-child`, (els) => els.map((el) => el.innerText.trim()));
          check(`${part.name} ${title}: the form lists ${part.settings.join(', ')}`, part.settings.every((f) => fields.includes(f)), JSON.stringify(fields));
          // WHY (lane fivebar-wire): a config row of the field's own key fills it (d6.js pageEnv); a vendor key of another name never does
          const values = await page.$$eval(`${selector} .cp-frow`, (rows) => Object.fromEntries(rows.map((row) => [row.querySelector('span').innerText.trim(), row.querySelector('input').value])));
          const filled = Object.keys(values).filter((label) => values[label] !== '' && values[label] !== '—'); // — = this field unread
          check(`${part.name} ${title}: the form shows the config's values for ${JSON.stringify(Object.keys(part.filled))} and nothing else`,
            Object.entries(part.filled).every(([label, want]) => want.test(values[label] || '')) && filled.length === Object.keys(part.filled).length, JSON.stringify(values));
          if (Object.keys(part.filled).length) await measure(page, `${selector} .cp-frow input:not([value=""])`, `${part.name} ${title}: a filled value`);
        }
        if (kind === 'values') {
          const text = await page.textContent(selector);
          check(`${part.name} ${title}: values drawn`, text.trim().length > 20, text.trim().slice(0, 160));
        }
        await shot(page, `${part.name}-${title.toLowerCase()}.png`);
      }
      await H.goTab(page, 'diagnostics').catch(() => {});
      await page.waitForTimeout(400);
      const diag = await page.textContent('.d6-panel').catch(() => '');
      if (part.name !== 'lamps') check(`${part.name}: Diagnostics says the firmware twin`, /open \(firmware twin\)/.test(diag), diag.slice(0, 200));
      else check('lamps: Diagnostics shows the relay check', /lamps are OFF/.test(diag), diag.slice(0, 200));
      await shot(page, `${part.name}-diagnostics.png`);
    }

    // the lamps' acts: on the entity, so a person runs them from Utilities with a confirm (never from the page's forms)
    const lamps = await node('host/lamps');
    check('lamps: switch_on, switch_off and identify are offered', JSON.stringify(((lamps.entity || {}).actions || []).map((a) => a.name)) === '["switch_on","switch_off","identify"]');

    check('no console errors or failed requests', watch.errors.length === 0, watch.errors.join(' | '));
    if (SHOTS) fs.writeFileSync(path.join(SHOTS, 'measured.json'), JSON.stringify(MEASURED, null, 1));
    await context.close();
  } catch (error) {
    check('the run finished without throwing', false, error.stack || String(error));
  } finally {
    await browser.close();
    H.stopServer(server.child);
  }
  process.exitCode = H.summary();
})();
