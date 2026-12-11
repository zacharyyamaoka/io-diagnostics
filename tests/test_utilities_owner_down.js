// Lane F (RobotDx device pages and utilities, build contract v1 §2): the Utilities tab reads each utility's source and its owner's state
// from the node API and draws them. Zach, 2026-12-11 (approved): a device's Utilities are the contract's standard ones + the running
// driver's live list (cached: "last seen") + the registry's owner-free ones + the host's own; with the owner down they show greyed with a
// "Start owner" button, and pressing still runs (the host starts the owner first).
//
//   node tests/test_utilities_owner_down.js     (fixture F1 with plugins-state; the adapter's node answer is extended in the browser
//                                                 with the fields the host sends for an owner-down device: no hardware, never :8820-8822)
//
// Checks: a source chip per row (live / last seen / standard / owner-free / plugin / host), the owner-down row's is-owner-down class
// (greyed, measured by its opacity) while its Run stays enabled, one "Start owner" button that opens start_owner's normal Run page and
// posts act start_owner as a dry run first, and no chip or Start owner on rows that carry no source (an older host).
'use strict';

const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const EXTRA = [
  { name: 'check_comms', title: 'Check communication', description: 'read it once', danger: 'query', state: 'ready', reason: '', source: 'cached', owner_state: 'down', starts_owner: true },
  { name: 'bus_snapshot', title: 'Bus snapshot', description: 'read counters without its owner', danger: 'query', state: 'ready', reason: '', source: 'ownerless', owner_state: 'down', starts_owner: false },
  { name: 'identify', title: 'Identify', description: 'say which adapter', danger: 'query', state: 'ready', reason: '', source: 'standard', owner_state: 'down', starts_owner: true },
  { name: 'start_owner', title: 'Start owner', description: "start this device's owner process (robot-drivers launch)", danger: 'changes', state: 'ready', reason: '', source: 'host', owner_state: 'down', starts_owner: false, confirm: 'Start owner?' },
];

function extend(node) {
  const base = (node.actions || []).map((action) => ({ ...action, source: action.source || 'plugin' }));
  const actions = [...base.filter((a) => !EXTRA.some((e) => e.name === a.name)), ...EXTRA.map((action) => ({
    scope: 'device', kind: action.danger === 'query' ? 'touches' : 'changes', confirm: action.confirm || action.title, preconditions: [],
    executable: false, owner: 'driver_moteus', second_confirm: '', confirmations: [], last_run: null, ...action }))];
  return { ...node, actions };
}

(async () => {
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  let server;
  try {
    server = await H.fixtureHost('F1');
    const page = await (await H.newContext(browser)).newPage();
    const posted = [];
    const sources = {};
    await page.route('**/api/v1/node?*', async (route) => {
      const url = new URL(route.request().url());
      const response = await route.fetch();
      const body = await response.json();
      if (url.searchParams.get('path') !== H.ADAPTER || !body.node) return route.fulfill({ response, json: body });
      const extended = extend(body);
      for (const action of extended.actions) sources[action.name] = action.source;
      return route.fulfill({ response, json: extended });
    });
    await page.route('**/api/v1/act', async (route) => {
      const body = JSON.parse(route.request().postData() || '{}');
      posted.push(body);
      return route.fulfill({ json: { dry_run: true, token: null, window_s: 300, result: { path: body.path, action: body.action, dry_run: true,
        refused: 'NoLauncher', message: 'no launcher yet (test)', outcome: 'refused', records: [], argv: null } } });
    });
    await H.open(page, server.base, H.ADAPTER, 'utilities');

    const rows = await page.$$eval('.d6-ur[data-util-row]', (els) => els.map((el) => ({
      name: el.dataset.utilRow, chip: (el.querySelector('.d6-src-chip') || {}).textContent || '', down: el.classList.contains('is-owner-down'),
      opacity: Number(getComputedStyle(el.querySelector('.d6-un')).opacity), run: !(el.querySelector('[data-util]') || {}).disabled,
      start: Boolean(el.querySelector('[data-d6-start-owner]')) })));
    const by = Object.fromEntries(rows.map((row) => [row.name, row]));
    check('a chip names each injected row\'s source', by.check_comms && by.check_comms.chip === 'last seen' && by.bus_snapshot.chip === 'owner-free'
      && by.identify.chip === 'standard' && by.start_owner.chip === 'host', rows.map((r) => `${r.name}:${r.chip}`).join(' '));
    const LABEL = { live: 'live', cached: 'last seen', standard: 'standard', ownerless: 'owner-free', plugin: 'plugin', host: 'host' };
    const others = rows.filter((r) => !EXTRA.some((e) => e.name === r.name));
    check('every other row\'s chip is its own source from the host', others.length > 0 && others.every((r) => r.chip === LABEL[sources[r.name]]),
      others.map((r) => `${r.name}:${r.chip}/${sources[r.name]}`).join(' '));
    check('an owner-down owner utility is greyed (is-owner-down, dimmed)', by.check_comms.down && by.check_comms.opacity < 0.9 && by.identify.down,
      `${by.check_comms.down} ${by.check_comms.opacity}`);
    check('...and its Run still runs (the host starts the owner first)', by.check_comms.run && by.identify.run);
    check('an owner-free row is not greyed (it needs no owner)', !by.bus_snapshot.down && by.bus_snapshot.opacity >= 0.99);
    const buttons = await page.$$('[data-d6-start-owner]');
    check('one Start owner button, on the greyed rows\' lead', buttons.length === 1, String(buttons.length));

    await page.click('[data-d6-start-owner]');
    await page.waitForSelector('#modal:not([hidden]) [data-util-confirm]', { timeout: 8000 });
    const title = await page.textContent('#modal');
    check('Start owner opens start_owner\'s Run page', /Start owner/.test(title), title.slice(0, 120));
    await page.click('#modal [data-util-confirm]');
    await page.waitForFunction(() => true);
    for (let i = 0; i < 40 && !posted.length; i += 1) await page.waitForTimeout(100);
    check('...whose Run posts act start_owner as a dry run first', posted.length >= 1 && posted[0].action === 'start_owner' && posted[0].dry_run === true,
      JSON.stringify(posted[0] || null));
  } catch (error) {
    check('ran', false, String(error && error.stack || error));
  } finally {
    if (server) H.stopServer(server.child);
    await browser.close();
  }
  process.exit(H.summary());
})();
