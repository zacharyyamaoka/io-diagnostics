// PEP 0018 fix lane (2026-12-11, the independent verifier's gaps 2, 3 and 5): what the Utilities tab says about a utility's source, the
// header's Utilities ▾ menu says too, and the State tab says where a registry page comes from.
//
//   node tests/test_utilities_sources_everywhere.js   (fixture F1 with plugins-state; the adapter's node answer is extended in the
//                                                       browser with the fields the host sends for an owner-down device: no hardware)
//
// Checks:
// - header menu: a source chip per row (the same words as the tab), the owner-down rows greyed (is-owner-down), one "Start owner" hint
//   with a start_owner button; the menu and the tab draw the chip from one shared helper (window.IOUtilitySource);
// - "last seen on <name>" on a cached row whose list was seen on another device, plain "last seen" on this one, in tab and menu;
// - State tab: a registry page's "From the contract — no owner attached" note shows (data-cp-registry), once, and survives the live
//   poll's note refresh.
'use strict';

const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check } = H;

const EXTRA = [
  { name: 'check_comms', title: 'Check communication', description: 'read it once', danger: 'query', state: 'ready', reason: '', source: 'cached', owner_state: 'down', starts_owner: true,
    seen_on: { device: 'usb:1209:2323:DEADBEEF', name: 'fdcanusb DEADBEEF', time: '2026-12-11T20:00:00Z', here: false } },
  { name: 'reset', title: 'Reset…', description: 'restart it', danger: 'interrupts', state: 'ready', reason: '', source: 'cached', owner_state: 'down', starts_owner: true,
    seen_on: { device: 'usb:1209:2323:272813EF', name: 'fdcanusb', time: '2026-12-11T20:00:00Z', here: true } },
  { name: 'bus_snapshot', title: 'Bus snapshot', description: 'read counters without its owner', danger: 'query', state: 'ready', reason: '', source: 'ownerless', owner_state: 'down', starts_owner: false },
  { name: 'identify', title: 'Identify', description: 'say which adapter', danger: 'query', state: 'ready', reason: '', source: 'standard', owner_state: 'down', starts_owner: true },
  { name: 'start_owner', title: 'Start owner', description: "start this device's owner process (robot-drivers launch)", danger: 'changes', state: 'ready', reason: '', source: 'host', owner_state: 'down', starts_owner: false, confirm: 'Start owner?' },
];
const PAGE = { schema: 'contract-page/0', title: 'CAN-FD bus', sections: [{ title: 'State', panels: [{ kind: 'values', title: 'Bus', source: 'state', side_effect: 'none',
  fields: [{ path: 'state', unit: '', label: 'state' }] }] }] };
const REGISTRY_PAGE = { id: 'can_bus', page: PAGE, problem: '', contract: 'can_bus', value: null, sources: {}, stamp: null, received: null, age_s: null, stale: false,
  source: 'registry', owner_state: 'down', children: ['servo', 'conveyor'], catalog: '/x/contracts.json' };

function extend(node) {
  const base = (node.actions || []).map((action) => ({ ...action, source: action.source || 'plugin' }));
  const actions = [...base.filter((a) => !EXTRA.some((e) => e.name === a.name)), ...EXTRA.map((action) => ({
    scope: 'device', kind: action.danger === 'query' ? 'touches' : 'changes', confirm: action.confirm || action.title, preconditions: [],
    executable: false, owner: 'driver_moteus', second_confirm: '', confirmations: [], last_run: null, ...action }))];
  return { ...node, actions, contract_page: REGISTRY_PAGE };
}

(async () => {
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  let server;
  try {
    server = await H.fixtureHost('F1');
    const page = await (await H.newContext(browser)).newPage();
    await page.route('**/api/v1/node?*', async (route) => {
      const url = new URL(route.request().url());
      const response = await route.fetch();
      const body = await response.json();
      if (url.searchParams.get('path') !== H.ADAPTER || !body.node) return route.fulfill({ response, json: body });
      return route.fulfill({ response, json: extend(body) });
    });

    // ---- the State tab: the registry note
    await H.open(page, server.base, H.ADAPTER, 'state');
    await page.waitForSelector('[data-d6-panel="state"]', { timeout: 8000 });
    const note = async () => page.$$eval('[data-d6-panel="state"] [data-cp-registry]', (els) => els.map((el) => el.textContent));
    let notes = await note();
    check('State tab shows the registry page\'s "From the contract" note', notes.length === 1 && /From the contract/.test(notes[0]) && /servo, conveyor/.test(notes[0]),
      JSON.stringify(notes));
    await page.waitForTimeout(2600); // two live-poll ticks: the note is redrawn from noteHtml
    notes = await note();
    check('...once, and still there after the live poll redraws the note', notes.length === 1, JSON.stringify(notes));

    // ---- the Utilities tab
    await H.goTab(page, 'utilities');
    const tab = await page.$$eval('.d6-ur[data-util-row]', (els) => Object.fromEntries(els.map((el) => [el.dataset.utilRow,
      { chip: ((el.querySelector('[data-src]') || {}).textContent || '').trim(), down: el.classList.contains('is-owner-down') }])));
    check('tab: a cached row seen on another device says "last seen on <name>"', tab.check_comms && tab.check_comms.chip === 'last seen on fdcanusb DEADBEEF',
      JSON.stringify(tab.check_comms));
    check('tab: a cached row seen on this device says "last seen"', tab.reset && tab.reset.chip === 'last seen', JSON.stringify(tab.reset));

    // ---- the header Utilities ▾ menu
    await page.click('#ent-util-btn');
    await page.waitForSelector('#ent-menu [data-util-row]', { timeout: 8000 });
    const menu = await page.$$eval('#ent-menu [data-util-row]', (els) => Object.fromEntries(els.map((el) => [el.dataset.utilRow,
      { chip: ((el.querySelector('[data-src]') || {}).textContent || '').trim(), down: el.classList.contains('is-owner-down'),
        opacity: Number(getComputedStyle(el.querySelector('.u-title') || el).opacity),
        run: !((el.querySelector('[data-util]') || {}).disabled) }])));
    const names = Object.keys(tab).filter((name) => name in menu);
    check('menu: a source chip on every row, the same words as the tab', names.length >= EXTRA.length && names.every((name) => menu[name].chip === tab[name].chip && menu[name].chip),
      names.map((name) => `${name}:${menu[name].chip}/${tab[name].chip}`).join(' '));
    check('menu: "last seen on fdcanusb DEADBEEF" on the row seen elsewhere', menu.check_comms && menu.check_comms.chip === 'last seen on fdcanusb DEADBEEF');
    check('menu: owner-down owner utilities are greyed (is-owner-down, dimmed) and still runnable',
      menu.check_comms.down && menu.identify.down && menu.check_comms.opacity < 0.9 && menu.check_comms.run, JSON.stringify(menu.check_comms));
    check('menu: an owner-free row is not greyed', menu.bus_snapshot && !menu.bus_snapshot.down);
    const hints = await page.$$eval('#ent-menu [data-start-owner-hint]', (els) => els.map((el) => ({ text: el.textContent,
      button: Boolean(el.querySelector('[data-util="start_owner"]')) })));
    check('menu: one "Start deployment" hint (the start_owner action\'s own title) with a start_owner button', hints.length === 1 && hints[0].button && /Start (owner|deployment)/.test(hints[0].text), JSON.stringify(hints));
    const shared = await page.evaluate(() => Boolean(window.IOUtilitySource && window.IOUtilitySource.chipText && window.IOUtilitySource.ownerDown));
    check('one shared helper draws both (window.IOUtilitySource)', shared);
  } catch (error) {
    check('ran', false, String(error && error.stack || error));
  } finally {
    if (server) H.stopServer(server.child);
    await browser.close();
  }
  process.exit(H.summary());
})();
