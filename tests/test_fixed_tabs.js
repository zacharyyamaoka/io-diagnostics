// The same five tabs on every part's page, always (docs/peps/0017; Zach, 2026-12-11: "we should have the exact same tabs basically for
// each thing, so I always know where to look"): Diagnostics · State · Configuration · Log · Utilities, in that order, for EVERY entity of
// every fixture below, with or without a contract page, a driver tab or a Command console. A contract page's Sections and a driver's own
// tabs are headed blocks inside those tabs; the command surface is a launcher in Utilities ("Open Command Panel", shown only where the
// part has one: the servo, never the camera or the NIC) that opens web/command/ in a tab of its own. Also: an old ?page= naming a
// removed tab opens State (Utilities for ?page=command), a remembered old tab id does too, State's jump list puts a block's heading
// under the sticky header (measured), and the reading poll runs only while State shows. IO_DIAG_SHOTS=<dir> saves the launcher shots.
//
//   node tests/test_fixed_tabs.js       (fixture F1 with plugins-state, plugins-contract-pages, plugins-three-parts and plugins-fivebar;
//                                         replays and firmware twins only: no hardware, never :8820-8822)
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const FIVE = 'diagnostics,state,config,log,utilities';
const TITLES = 'Diagnostics,State,Configuration,Log,Utilities';
const FIXTURES = [
  { name: 'plugins-state', plugins: null },
  { name: 'plugins-contract-pages', plugins: path.join(H.ROOT, 'tests', 'fixtures', 'plugins-contract-pages'), wait: 'host' },
  { name: 'plugins-three-parts', plugins: path.join(H.ROOT, 'tests', 'fixtures', 'plugins-three-parts'), wait: 'host/lamps' },
  { name: 'plugins-fivebar', plugins: path.join(H.ROOT, 'tests', 'fixtures', 'plugins-fivebar'), wait: 'host/usb1/port-1-3/usb-1-3/can/14' },
];
const SERVO = 'host/usb1/port-1-3/usb-1-3/can/11';         // plugins-contract-pages: a SERVO page (State, Command, Settings)
const C1 = 'host/usb1/port-1-3/usb-1-3/can/14';            // plugins-fivebar: a c1 with a Command console

const SHOTS = process.env.IO_DIAG_SHOTS || '';
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const tabsNow = (page) => page.evaluate(() => [...document.querySelectorAll('.d6-tab')].map((t) => [t.dataset.d6Tab, t.textContent.replace(/\d+$/, '').trim()]));
const blocksNow = (page) => page.$$eval('.d6-panel .d6-blk-h', (els) => els.map((el) => el.textContent.trim()));

(async () => {
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  // WHY d6 pinned (docs/peps/0023): this suite measures d6's own State / Configuration (contract blocks, flat rows, the Edit… form);
  // the default is d7 now (tests/test_state_config_splice.js), and d6 stays a pick in the Prototype picker. No assertion changed.
  require('./pin_layout').pinDetailLayout(browser, 'd6');
  const servers = [];
  try {
    for (const fixture of FIXTURES) {
      const root = fs.mkdtempSync(path.join(os.tmpdir(), 'fixed-tabs-'));
      const server = await H.startServer(root, 'F1', {}, fixture.plugins ? { plugins: fixture.plugins } : {});
      servers.push(server);
      const { base } = server;
      if (fixture.wait) {
        const ready = await H.waitFor(async () => {
          const node = await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(fixture.wait)}`).catch(() => ({}));
          return node.contract_page || node.entity;
        }, 120000, 500);
        check(`${fixture.name}: its plugins report`, Boolean(ready));
      } else await H.wait(4000);
      const state = await H.getJson(base, '/api/v1/state');
      const paths = [];
      const walk = (node) => { paths.push(node.path); (node.children || []).forEach(walk); };
      walk(state.tree);
      const context = await H.newContext(browser, 'light');
      const page = await context.newPage();
      const watch = H.watchErrors(page, base);
      await H.open(page, base, 'host');
      const wrong = [];
      let drawn = 0;
      for (const entity of paths) {
        // goTo returns once the entity's /node answered (S.node is it): the page drawn from the host's answer, not the tree's row
        await H.goTo(page, entity);
        await page.waitForTimeout(200);
        const tabs = await tabsNow(page);
        if (tabs.length) drawn += 1;
        if (tabs.map(([id]) => id).join() !== FIVE || tabs.map(([, t]) => t).join() !== TITLES) wrong.push([entity, tabs.map(([, t]) => t).join() || 'no tab bar']);
      }
      check(`${fixture.name}: every one of its ${paths.length} entities shows exactly ${TITLES.replace(/,/g, ' · ')}`, wrong.length === 0 && drawn === paths.length, JSON.stringify(wrong.slice(0, 6)));

      if (fixture.name === 'plugins-contract-pages') {
        // an old link naming a contract section's tab (page-1) and a remembered driver tab (processes) both open State
        await H.open(page, base, SERVO, 'page-1');
        check('an old ?page=page-1 opens State', (await H.tabOf(page)) === 'state', await H.tabOf(page));
        await H.open(page, base, 'host', 'diagnostics');
        await page.evaluate(() => localStorage.setItem(`io-diagnostics.entity-tab.${S.node.node.kind || 'device'}`, 'processes'));
        await H.open(page, base, 'host');
        check('a remembered tab id from before (processes) opens State', (await H.tabOf(page)) === 'state', await H.tabOf(page));
        check('the Computer\'s State: Overview, Clock, Filesystems, Processes as headed blocks', (await blocksNow(page)).join() === 'Overview,Clock,Filesystems,Processes', (await blocksNow(page)).join());
        // the jump list: a block's heading lands just below the sticky header, never behind it (measured); a block near the end lands
        // as high as the page can scroll, still visible
        for (const id of ['section-1', 'driver-processes']) {
          await page.click(`[data-d6-jumplist] [data-d6-goto="${id}"]`);
          await page.waitForTimeout(400);
          const box = await page.evaluate((block) => {
            const scroller = document.getElementById('detail');
            const top = document.querySelector('.d6-top').getBoundingClientRect();
            const head = document.querySelector(`[data-d6-block="${block}"] .d6-blk-h`).getBoundingClientRect();
            return { headerBottom: Math.round(top.bottom), heading: Math.round(head.top), bottom: Math.round(head.bottom), viewport: innerHeight,
              atEnd: scroller.scrollTop >= scroller.scrollHeight - scroller.clientHeight - 1 };
          }, id);
          const ok = box.heading >= box.headerBottom && box.bottom <= box.viewport && (box.heading <= box.headerBottom + 40 || box.atEnd);
          check(`the jump list brings ${id}'s heading into view just under the header`, ok, JSON.stringify(box));
        }
        // live: one /api/v1/reading per second for the State blocks' plotted fields, while State shows
        const asked = [];
        page.on('request', (request) => { if (request.url().includes('/api/v1/reading')) asked.push(request.url()); });
        await page.waitForTimeout(2600);
        check('State polls /api/v1/reading once a second for its blocks\' plotted fields', asked.length >= 2 && asked.length <= 4 && asked.every((u) => /fields=[^&]+/.test(u)), `${asked.length} · ${decodeURIComponent(asked[0] || '')}`);
        await H.goTab(page, 'log');
        asked.length = 0;
        await page.waitForTimeout(1600);
        check('leaving State stops the reading poll', asked.length === 0, String(asked.length));
        // the command surface: a launcher in Utilities where the part has one (SERVO's Command section), nothing on a camera or a NIC
        await H.open(page, base, SERVO, 'utilities');
        const launcher = await page.$eval('[data-d6-launcher="command"]', (row) => row.innerText.replace(/\s+/g, ' ')).catch(() => '');
        check('the servo\'s Utilities lists "Open Command Panel", marked as moving hardware; no command form inline',
          /Open Command Panel/.test(launcher) && /makes hardware move/.test(launcher) && !(await page.$('.d6-panel [data-cp-kind="command_form"]')), launcher);
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, 'servo-utilities-launcher.png') });
        const panel = await H.openCommandPanel(page);
        check('the launcher opens the Command Panel on its own page, drawing SERVO\'s command form', /\/command\/\?path=/.test(panel.url()) && Boolean(await panel.$('[data-cp-kind="command_form"]')), panel.url());
        if (SHOTS) await panel.screenshot({ path: path.join(SHOTS, 'servo-command-panel.png') });
        await panel.close();
        for (const [what, part] of [['camera', H.CAMERA], ['NIC', 'host/net-enp6s0']]) {
          await H.open(page, base, part, 'utilities');
          check(`no launcher on the ${what} (no command section, no console)`, !(await page.$('[data-d6-launcher="command"]')));
        }
        const empty = await H.open(page, base, 'host/usb1', 'utilities').then(() => page.textContent('.d6-panel'));
        check('an empty tab is still a tab and says so', /registers no utilities/.test(empty), empty.slice(0, 120));
      }
      if (fixture.name === 'plugins-fivebar') {
        await H.open(page, base, C1, 'utilities');
        check('the c1\'s Utilities: the launcher, and no console on the page', Boolean(await page.$('[data-d6-launcher="command"]')) && !(await page.$('[data-cmd]')));
        const panel = await H.openCommandPanel(page);
        await panel.waitForFunction(() => /console open on the firmware twin/.test((document.querySelector('.iocon-out') || {}).innerText || ''), null, { timeout: 60000 });
        check('the c1\'s Command Panel runs the Command console (firmware twin)', Boolean(await panel.$('[data-cmd-dial]')));
        if (SHOTS) await panel.screenshot({ path: path.join(SHOTS, 'c1-command-panel.png') });
        await panel.close();
      }
      check(`${fixture.name}: no console errors or failed requests`, watch.errors.length === 0, watch.errors.slice(0, 4).join(' | '));
      await context.close();
      H.stopServer(server.child);
    }
  } catch (error) {
    check('the run finished without throwing', false, error.stack || String(error));
  } finally {
    await browser.close();
    for (const server of servers) H.stopServer(server.child);
  }
  process.exitCode = H.summary();
})();
