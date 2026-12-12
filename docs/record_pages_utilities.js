#!/usr/bin/env node
// Stills and the hero clip for the "a device's page and Utilities come from its contract" report (PEP 0018, 2026-12-11), taken from
// a REAL running server in headless Chrome. Nothing here can press a utility for real: every POST /api/v1/act that is not a dry run
// is aborted in the browser, and the page's runUtility() (the step after a good dry run) is replaced by a no-op before any click.
//
//   /usr/bin/node /home/bam/io-monitor/docs/record_pages_utilities.js <base url> <phase> <out dir>
//
// phases (each one a server state the report shows; the server is started by hand, see docs/build_pages_utilities_report.py):
//   standard  no owner has ever run for this state dir   -> the adapter's page + Utilities from the registry contract alone
//   up        the stand-in owner (tests/fixtures/plugins-component/fake_owner.py, an IdealServo twin) is attached
//   cached    the stand-in owner has stopped              -> "last seen" utilities, greyed, Start deployment; plus the hero clip
// Writes <out>/<phase>-*.png (+ hero.webm and hero.json for `cached`). Re-recorded after the PEP 0018 fix lane (63ed07e): the State tab
// shot also reads the registry note ([data-cp-registry]) and the `menu-*` shots open the header's Utilities ▾ menu.
'use strict';

const fs = require('fs');
const path = require('path');

const PLAYWRIGHT = process.env.IO_DIAG_PLAYWRIGHT || '/home/bam/aruco-studio/web/node_modules/playwright';
const CHROME = '/usr/bin/google-chrome';
const { chromium } = require(PLAYWRIGHT);
const VIEWPORT = { width: 1400, height: 900 };
const ADAPTER = 'host/usb1/port-1-3/usb-1-3'; // fdcanusb 272813EF
const ADAPTER2 = 'host/usb1/port-1-7/usb-1-7'; // fdcanusb 12038DC8 (the belt's adapter; never had an owner here)
const BOARD = `${ADAPTER}/can11`;

const [base, phase, out] = process.argv.slice(2);
if (!base || !phase || !out) { console.error('usage: record_pages_utilities.js <base> <standard|up|cached> <out>'); process.exit(2); }
fs.mkdirSync(out, { recursive: true });

async function guard(page, answers) {
  // WHY: a real run on an owner-down row calls `robot-drivers launch` on a real adapter; the report is dry-run only
  await page.route('**/api/v1/act', async (route) => {
    const body = JSON.parse(route.request().postData() || '{}');
    if (body.dry_run !== true) { answers.push({ blocked: body }); return route.abort(); }
    // WHY continue, not fetch+fulfill: route.fetch drops Sec-Fetch-Site and the server refuses it (NotSameOrigin)
    return route.continue();
  });
  page.on('response', async (response) => {
    if (!response.url().endsWith('/api/v1/act') || response.request().method() !== 'POST') return;
    const posted = JSON.parse(response.request().postData() || '{}');
    try { answers.push({ posted, answer: await response.json() }); } catch (_) { /* aborted */ }
  });
  await page.addInitScript(() => { window.addEventListener('DOMContentLoaded', () => { window.runUtility = () => {}; }); });
}

async function open(page, sel, tab, scheme = 'light') {
  await page.goto(`${base}/?sel=${encodeURIComponent(sel)}${tab ? `&page=${tab}` : ''}`);
  await page.waitForFunction((p) => typeof S !== 'undefined' && S.built && S.node && S.node.node.path === p && document.querySelector('.d6-tabs'), sel, { timeout: 30000 });
  await page.evaluate(() => { window.runUtility = () => {}; });
  // WHY data-theme: the app's host pin (data-ui convention) outranks a remembered mode, so dark is really dark
  await page.evaluate((mode) => { document.documentElement.dataset.theme = mode; }, scheme);
  await page.waitForTimeout(1500);
}

async function shot(browser, scheme, sel, tab, name) {
  const context = await browser.newContext({ viewport: VIEWPORT, colorScheme: scheme });
  const page = await context.newPage();
  const answers = [];
  await guard(page, answers);
  await open(page, sel, tab, scheme);
  await page.screenshot({ path: path.join(out, `${phase}-${name}-${scheme}.png`) });
  // the registry line on the State tab, read once now and once after two live-poll ticks (the poll redraws [data-cp-note])
  const note = () => page.$$eval('[data-cp-registry]', (els) => els.map((el) => el.textContent.trim()));
  const registryNote = tab === 'state' ? { now: await note(), afterPoll: await page.waitForTimeout(2600).then(note) } : undefined;
  const rows = await page.$$eval('.d6-ur[data-util-row]', (els) => els.map((el) => ({ name: el.dataset.utilRow,
    chip: (el.querySelector('.d6-src-chip') || {}).textContent || '', down: el.classList.contains('is-owner-down') })));
  await context.close();
  return { name: `${phase}-${name}-${scheme}`, sel, tab, rows, registryNote, blocked: answers.filter((a) => a.blocked).length };
}

// the header's Utilities ▾ menu, open over the State tab: the same source chips, owner-down grey and one Start deployment line as the tab
async function menu(browser, scheme, sel, name) {
  const context = await browser.newContext({ viewport: VIEWPORT, colorScheme: scheme });
  const page = await context.newPage();
  const answers = [];
  await guard(page, answers);
  await open(page, sel, 'state', scheme);
  await page.click('#ent-util-btn');
  await page.waitForSelector('#ent-menu [data-util-row]', { timeout: 8000 });
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(out, `${phase}-${name}-${scheme}.png`) });
  const rows = await page.$$eval('#ent-menu [data-util-row]', (els) => els.map((el) => ({ name: el.dataset.utilRow,
    chip: ((el.querySelector('[data-src]') || {}).textContent || '').trim(), down: el.classList.contains('is-owner-down') })));
  const hints = await page.$$eval('#ent-menu [data-start-owner-hint]', (els) => els.map((el) => el.textContent.trim()));
  await context.close();
  return { name: `${phase}-${name}-${scheme}`, sel, tab: 'menu', rows, hints, blocked: answers.filter((a) => a.blocked).length };
}

async function caption(page, text) {
  await page.evaluate((t) => {
    let el = document.getElementById('report-caption');
    if (!el) {
      el = document.createElement('div');
      el.id = 'report-caption';
      el.style.cssText = 'position:fixed;left:50%;bottom:44px;transform:translateX(-50%);z-index:99999;max-width:900px;padding:10px 16px;'
        + 'border-radius:10px;background:rgba(17,24,39,.92);color:#fff;font:500 14px/1.45 system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.3)';
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);
}

async function hero(browser) {
  const context = await browser.newContext({ viewport: VIEWPORT, colorScheme: 'light', recordVideo: { dir: out, size: VIEWPORT } });
  const page = await context.newPage();
  const answers = [];
  await guard(page, answers);
  await open(page, ADAPTER, '');
  await caption(page, 'fdcanusb 272813EF — its owner has stopped');
  await page.waitForTimeout(1800);
  await page.click('[data-d6-tab="utilities"]');
  await page.waitForTimeout(400);
  await caption(page, 'Utilities: the owner\'s last-seen list, greyed, each still runnable; Start deployment on top');
  await page.waitForTimeout(2600);
  // check_comms is a quiet query: one click = the dry run, then (here a no-op) the run; its answer comes from the real server
  await page.click('.d6-ur[data-util-row="check_comms"] [data-util]');
  for (let i = 0; i < 80 && !answers.some((a) => a.answer); i += 1) await page.waitForTimeout(100);
  const got = answers.find((a) => a.answer);
  const result = (got && got.answer && got.answer.result) || {};
  await caption(page, `Run → the server's dry-run answer: ${result.outcome || '?'} · will start owner: ${result.will_start_owner} — “${result.message || ''}” (the real run is held for this recording)`);
  await page.waitForTimeout(5200);
  // Start deployment (the host's start_owner) opens its own Run page (a dry run on open; Run is never pressed here)
  await page.click('[data-d6-start-owner]');
  await page.waitForSelector('#modal:not([hidden]) [data-util-confirm]', { timeout: 8000 });
  for (let i = 0; i < 80 && answers.filter((a) => a.answer).length < 2; i += 1) await page.waitForTimeout(100);
  const second = answers.filter((a) => a.answer)[1];
  const startResult = (second && second.answer && second.answer.result) || {};
  await caption(page, `Start deployment → its Run page; dry run: ${startResult.outcome || '?'} — “${startResult.message || ''}”`);
  await page.waitForTimeout(4200);
  const video = page.video();
  await context.close();
  fs.renameSync(await video.path(), path.join(out, 'hero.webm'));
  fs.writeFileSync(path.join(out, 'hero.json'), JSON.stringify({ answers }, null, 2));
  return { hero: 'hero.webm', answers };
}

(async () => {
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const notes = [];
  try {
    for (const scheme of ['light', 'dark']) {
      if (phase === 'standard') {
        notes.push(await shot(browser, scheme, ADAPTER, 'utilities', 'adapter-utilities'));
        notes.push(await shot(browser, scheme, ADAPTER, 'state', 'adapter-state'));
      } else if (phase === 'up') {
        notes.push(await shot(browser, scheme, BOARD, 'utilities', 'board-utilities'));
        notes.push(await shot(browser, scheme, ADAPTER, 'utilities', 'adapter-utilities'));
        if (scheme === 'light') notes.push(await shot(browser, scheme, BOARD, 'state', 'board-state'));
        if (scheme === 'light') notes.push(await menu(browser, scheme, BOARD, 'board-menu'));
      } else if (phase === 'cached') {
        notes.push(await shot(browser, scheme, ADAPTER, 'utilities', 'adapter-utilities'));
        if (scheme === 'light') notes.push(await shot(browser, scheme, ADAPTER2, 'utilities', 'adapter2-utilities'));
        notes.push(await menu(browser, scheme, ADAPTER2, 'adapter2-menu'));
      }
    }
    if (phase === 'cached') notes.push(await hero(browser));
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(out, `${phase}.json`), JSON.stringify(notes, null, 2));
  console.log(JSON.stringify(notes.map((n) => n.name || n.hero)));
})();
