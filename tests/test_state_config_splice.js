// The State + Configuration splice (docs/peps/0023), the default detail layout d7, in the REAL page on a real Host:
//   1. tests/fixtures/plugins-state-config: the state fixture's joint (10 Hz State over `watch`, an editable board) plus the 2116 settings
//      of a real moteus c1 dump, every row saying when it applies (the fixture's stand-in for the driver's declaration);
//   2. tests/fixtures/plugins-component/moteus_twin.toml: driver_moteus' firmware twin read ONLY through its like_keras component
//      (plugins/component_subscriber.py), whose current_config declares each field's tier (skipped where that env is missing).
// Proves: d7 is the default and d6 one pick away; State is a tree with a one-line answer, a sparkline column that toggles, fields added
// to a plot pane (two series overlaid, then stacked), a resizable split remembered across a reload; Configuration is two sections from
// `applies` (absent = live), fuzzy dot-segment search ("pid kp"), go-to-path (prefix suggestion + Enter), inline edit through the edit
// session (start confirm, Enter, the pending bar counting live vs restart, the safety second confirm inline, Activity events, Revert all);
// no console error and no horizontal page scroll. Screenshots (light + dark, 1280x800) go to the main checkout's reports/media.
//
//   node tests/test_state_config_splice.js          (fixture hosts on scratch ports; no hardware, never :8820-8822)
'use strict';

const H = require('./entity_harness');
const { chromium } = require(H.PLAYWRIGHT);
const { check, BOARD } = H;

const SHOTS = process.env.IO_DIAG_SHOTS || '/home/bam/io-monitor/reports/media/state-config-splice-2026-12-11';
const VIEW = { width: 1280, height: 800 };
const TWIN = H.path.join(H.ROOT, 'tests', 'fixtures', 'plugins-component', 'moteus_twin.toml');

async function shot(page, name) {
  H.fs.mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(350);
  await page.screenshot({ path: H.path.join(SHOTS, `${name}.png`) });
}
const noSideScroll = (page) => page.evaluate(() => {
  const doc = document.scrollingElement;
  const detail = document.getElementById('detail');
  return { page: doc.scrollWidth - doc.clientWidth, detail: detail ? detail.scrollWidth - detail.clientWidth : 0 };
});
async function waitConfig(base, path, min) {
  return H.waitFor(async () => {
    const node = await H.getJson(base, `/api/v1/node?path=${encodeURIComponent(path)}`).catch(() => ({}));
    return (node.config || []).length >= min ? node : false;
  }, 90000, 500);
}
async function search(page, tab, text) {
  const box = page.locator(`[data-sc-search="${tab}"]`);
  await box.click();
  await box.fill('');
  await box.type(text, { delay: 15 });
  await page.waitForTimeout(250);
}

async function fixtureRun(browser) {
  const root = H.fs.mkdtempSync(H.path.join(H.os.tmpdir(), 'sc-splice-'));
  const server = await H.startServer(root, 'F1', {}, { plugins: H.path.join(H.ROOT, 'tests', 'fixtures', 'plugins-state-config') });
  try {
    const node = await waitConfig(server.base, BOARD, 2000);
    check('the host keeps every setting of the dump and the board (2116 + 1)', node && node.config.length === 2117, node && node.config.length);
    const byKey = new Map(node.config.map((row) => [row.key, row]));
    const restart = node.config.filter((row) => row.applies === 'restart').length;
    check('applies passes through the host: the record\'s word, and absent reads as live',
      byKey.get('aux1.pins.0.mode').applies === 'restart' && byKey.get('servo.max_current_A').applies === 'live' && restart > 10, { restart });

    for (const mode of ['light', 'dark']) {
      const context = await browser.newContext({ viewport: VIEW, colorScheme: mode });
      const page = await context.newPage();
      const watch = H.watchErrors(page, server.base);
      await H.open(page, server.base, BOARD, 'state');
      await page.waitForFunction(() => document.querySelectorAll('.sc-state .sc-l').length > 3, null, { timeout: 15000 });
      if (mode === 'light') {
        check('d7 (tree + plot) is the default layout, with no pick remembered', await page.evaluate(() => S.layout) === 'd7', await page.evaluate(() => S.layout));
        check('the five tabs are unchanged', (await page.evaluate(() => [...document.querySelectorAll('.d6-tab')].map((t) => t.dataset.d6Tab).join())) === 'diagnostics,state,config,log,utilities');
      }
      const state = await page.evaluate(() => ({
        sum: document.querySelector('[data-sc-sum]').textContent, rows: document.querySelectorAll('.sc-l').length,
        sparks: document.querySelectorAll('.sc-l .sc-spark').length, mono: getComputedStyle(document.querySelector('.sc-l .sc-v')).fontFamily,
        keys: [...document.querySelectorAll('.sc-l.num')].map((el) => el.dataset.scKey),
      }));
      if (mode === 'light') {
        check('State: every field a row in its folder, one line on top answers in words', state.rows >= 5 && /fields? within their limits|declares no limits|error|warning/.test(state.sum), state);
        check('State values are monospace', /mono/i.test(state.mono), state.mono);
        // the sparkline column toggles (and is remembered)
        await page.click('[data-sc-sparks]');
        await page.waitForTimeout(250);
        const off = await page.evaluate(() => ({ cls: document.querySelector('.sc-state').classList.contains('sparks'), n: document.querySelectorAll('.sc-l .sc-spark').length }));
        await page.click('[data-sc-sparks]');
        await page.waitForFunction(() => document.querySelectorAll('.sc-l .sc-spark').length > 0, null, { timeout: 5000 });
        check('the sparkline column toggles off and on', state.sparks > 0 && !off.cls && off.n === 0, { before: state.sparks, off });
      }
      // two fields onto the plot
      // two fields that move (position, velocity) when the part has them, else the first two numbers
      const moving = state.keys.filter((k) => /position|velocity/.test(k));
      const [a, b] = moving.length >= 2 ? moving : state.keys;
      await page.click(`[data-sc-plot="${a}"]`);
      await page.click(`[data-sc-plot="${b}"]`);
      await page.waitForFunction(() => document.querySelectorAll('.sc-chart path[stroke]').length >= 2, null, { timeout: 8000 });
      const plotted = await page.evaluate(() => ({ lines: document.querySelectorAll('.sc-chart path[stroke]').length, legend: [...document.querySelectorAll('.sc-lg .sc-lk')].map((e) => e.textContent),
        mm: [...document.querySelectorAll('.sc-lg .sc-lmm')].map((e) => e.textContent) }));
      await page.selectOption('[data-sc-window]', '10');
      await page.waitForTimeout(300);
      check(`${mode}: two fields overlaid on the plot, the legend with now and min … max`, plotted.lines === 2 && plotted.legend.join() === [a, b].join() && plotted.mm.every((t) => /…/.test(t)), plotted);
      await shot(page, `state-plot-2-series-${mode}`);
      if (mode === 'light') {
        // the tree | plot boundary drags, and the width survives a reload; the plotted fields too (per entity kind)
        const split = await page.locator('.sc-split').boundingBox();
        const before = (await page.locator('.sc-plot').boundingBox()).width;
        await page.mouse.move(split.x + 3, split.y + 40);
        await page.mouse.down();
        await page.mouse.move(split.x - 117, split.y + 40, { steps: 6 });
        await page.mouse.up();
        await page.waitForTimeout(250);
        const after = (await page.locator('.sc-plot').boundingBox()).width;
        await page.reload();
        await H.ready(page);
        await page.waitForFunction(() => document.querySelectorAll('.sc-chart path[stroke]').length >= 2, null, { timeout: 15000 });
        const kept = (await page.locator('.sc-plot').boundingBox()).width;
        check('the plot pane is resizable and keeps its width and its fields across a reload', after - before > 100 && Math.abs(kept - after) < 3, { before, after, kept });
        // stacked: one chart per field
        await page.click('[data-sc-layout="stack"]');
        await page.waitForTimeout(250);
        const stacked = await page.evaluate(() => document.querySelectorAll('.sc-chart').length);
        await page.click('[data-sc-layout="overlay"]');
        check('Stack draws one chart per field', stacked === 2, stacked);
        // pause freezes the plot (the tree keeps moving)
        await page.click('[data-sc-pause]');
        const frozen = await page.evaluate(() => document.querySelector('.sc-chart path[stroke]').getAttribute('d'));
        await page.waitForTimeout(1200);
        const still = await page.evaluate(() => document.querySelector('.sc-chart path[stroke]').getAttribute('d'));
        await page.click('[data-sc-pause]');
        check('Pause freezes the plot', frozen === still);
        // fuzzy search on State
        await search(page, 'state', state.keys[0].split('.').pop().slice(0, 3));
        const hits = await page.evaluate(() => document.querySelectorAll('.sc-l').length);
        await page.keyboard.press('Escape');
        check('State search narrows the tree', hits >= 1 && hits < state.rows, { hits, of: state.rows });
      }
      await shot(page, `state-${mode}`);

      // ---- Configuration ----------------------------------------------------------------------------------------------------
      await H.goTab(page, 'config');
      await page.waitForSelector('[data-sc-section="live"]');
      const sections = await page.evaluate(() => [...document.querySelectorAll('[data-sc-section]')].map((s) => ({ id: s.dataset.scSection, title: s.querySelector('h3').textContent, n: s.querySelector('.sc-ch .sc-cnt').textContent })));
      if (mode === 'light') {
        check('Configuration: two sections, Applies live and Applies after a restart, counted from applies',
          sections.length === 2 && sections[0].title === 'Applies live' && sections[1].title === 'Applies after a restart' && Number(sections[1].n) === restart && Number(sections[0].n) === 2117 - restart, sections);
      }
      await shot(page, `config-sections-${mode}`);
      if (mode === 'light') {
        // 2117 settings stay fast: Unfold all draws at most 100 rows per folder (Show more), measured click to painted frame
        const unfold = await page.evaluate(() => new Promise((resolve) => {
          const t0 = performance.now();
          document.querySelector('[data-sc-expand="config"]').click();
          requestAnimationFrame(() => requestAnimationFrame(() => resolve({ ms: Math.round(performance.now() - t0), rows: document.querySelectorAll('.sc-c').length,
            more: document.querySelectorAll('.sc-more').length })));
        }));
        await page.click('[data-sc-collapse="config"]');
        check('Unfold all on 2117 settings paints in under a second, long folders paged', unfold.ms < 1000 && unfold.rows < 2117 && unfold.more > 0, unfold);
        // V5 fuzzy dot-segment search
        await search(page, 'config', 'pid kp');
        const fuzzy = await page.evaluate(() => [...document.querySelectorAll('.sc-c')].map((r) => r.dataset.scCkey));
        check('fuzzy search: "pid kp" finds servo.pid_position.kp', fuzzy.includes('servo.pid_position.kp') && fuzzy.length < 40, fuzzy.slice(0, 8));
        // V3 go-to-path: a prefix, its suggestions, Enter
        await search(page, 'config', 'servo.max_cur');
        const sugg = await page.evaluate(() => [...document.querySelectorAll('[data-sc-goto]')].map((b) => b.dataset.scGoto));
        await page.keyboard.press('Enter');
        await page.waitForTimeout(400);
        const landed = await page.evaluate(() => { const row = document.querySelector('[data-sc-ckey="servo.max_current_A"]'); return row ? { section: row.closest('[data-sc-section]').dataset.scSection, flash: row.classList.contains('sc-flash'), query: document.querySelector('[data-sc-search="config"]').value } : null; });
        check('go-to-path: prefix suggestions, Enter opens the folders down to it and flashes it', sugg[0] === 'servo.max_current_A' && landed && landed.flash && landed.query === '', { sugg, landed });
        check('a record without applies is under Applies live', landed && landed.section === 'live', landed);

        // inline edit through the edit session: the one confirm naming the board, then Enter
        await page.click('[data-sc-edit="servo.max_current_A"]');
        await page.waitForSelector('[data-er-confirm="start"]');
        await shot(page, 'config-start-edit-light');
        await page.click('[data-er-confirm="start"]');
        await page.waitForSelector('[data-er-cfg="servo.max_current_A"]', { timeout: 8000 });
        // a safety key asks once more, inline under its row
        await page.fill('[data-er-cfg="servo.max_current_A"]', '22');
        await page.press('[data-er-cfg="servo.max_current_A"]', 'Enter');
        await page.waitForSelector('.sc-confirm [data-er-confirm="safety"]', { timeout: 5000 });
        check('a safety setting asks a second confirm inline, under its row', await page.evaluate(() => Boolean(document.querySelector('.sc-confirm')) && !document.querySelector('.d6-modal')));
        await page.click('.sc-confirm [data-er-cancel]');
        // a live setting
        await page.goto(`${server.base}/?sel=${encodeURIComponent(BOARD)}&page=config`);
        await H.ready(page);
        await search(page, 'config', 'servo.default_t');
        await page.keyboard.press('Enter');
        await page.waitForSelector('[data-sc-edit="servo.default_timeout_s"]');
        await page.click('[data-sc-edit="servo.default_timeout_s"]');
        await page.waitForSelector('[data-er-confirm="start"]');
        await page.click('[data-er-confirm="start"]');
        await page.waitForSelector('[data-er-cfg="servo.default_timeout_s"]', { timeout: 8000 });
        await page.fill('[data-er-cfg="servo.default_timeout_s"]', '0.3');
        await page.press('[data-er-cfg="servo.default_timeout_s"]', 'Enter');
        await page.waitForFunction(() => /1<\/b> live change not saved/.test((document.querySelector('[data-sc-pending]') || {}).innerHTML || ''), null, { timeout: 15000 });
        // a setting that applies after a restart (an enum: a pick applies at once)
        await search(page, 'config', 'aux1.pins.0.mode');
        await page.keyboard.press('Enter');
        await page.waitForSelector('[data-sc-edit="aux1.pins.0.mode"]');
        await page.click('[data-sc-edit="aux1.pins.0.mode"]');
        await page.waitForSelector('select[data-er-cfg="aux1.pins.0.mode"]');
        await page.selectOption('select[data-er-cfg="aux1.pins.0.mode"]', 'off');
        await page.waitForFunction(() => /waits for a restart/.test((document.querySelector('[data-sc-pending]') || {}).textContent || ''), null, { timeout: 15000 });
        const bar = await page.evaluate(() => ({ text: document.querySelector('[data-sc-pending]').textContent, sticky: getComputedStyle(document.querySelector('[data-sc-pending]')).position,
          buttons: [...document.querySelectorAll('[data-sc-pending] button')].map((b) => b.textContent),
          badge: [...document.querySelectorAll('[data-sc-section="restart"] .sc-b.pend')].map((b) => b.textContent),
          row: (document.querySelector('[data-sc-ckey="aux1.pins.0.mode"] .sc-notes') || {}).textContent }));
        check('the sticky bar counts live changes and those waiting for a restart, with Revert all and Save to board',
          /1 live change not saved/.test(bar.text) && /1 waits for a restart/.test(bar.text) && bar.sticky === 'sticky' && bar.buttons.includes('Revert all') && bar.buttons.includes('Save to board'), bar);
        check('the restart row and its folder say it is pending', /runs after Save and a restart/.test(bar.row || '') && bar.badge.some((t) => /1 pending/.test(t)), bar);
        await shot(page, 'config-edit-pending-light');
        const activity = JSON.stringify(await H.getJson(server.base, '/api/v1/activity?limit=200'));
        check('every write is an Activity event (the host\'s guarantee, unchanged)', /ConfigSet/.test(activity) && /ConfigEditStarted/.test(activity));
        const board = JSON.parse(H.fs.readFileSync(server.board.file, 'utf8'));
        check('the board took both writes (live in RAM, not stored)', board.live['servo.default_timeout_s'] === 0.3 && board.live['aux1.pins.0.mode'] === 'off' && board.stored['servo.default_timeout_s'] === 0.1, board.live);
        await page.click('[data-er-revert]');
        await page.waitForFunction(() => !document.querySelector('[data-sc-pending]'), null, { timeout: 15000 });
        check('Revert all puts the stored values back and the bar goes', JSON.parse(H.fs.readFileSync(server.board.file, 'utf8')).live['servo.default_timeout_s'] === 0.1);
        const scroll = await noSideScroll(page);
        check('no horizontal page scroll (Configuration)', scroll.page <= 0 && scroll.detail <= 0, scroll);
        // d6 stays one pick away
        await page.selectOption('#detail-layout', 'd6');
        await page.waitForSelector('.d6-ctl', { timeout: 8000 });
        const d6 = await page.evaluate(() => ({ tree: Boolean(document.querySelector('.sc-config')), old: Boolean(document.querySelector('.d6-ctl [data-er-start], .d6-ctl [data-er-stop]')) }));
        await page.selectOption('#detail-layout', 'd7');
        check('the Prototype picker keeps d6 selectable', !d6.tree && d6.old, d6);
      } else {
        await page.click('[data-sc-expand="config"]');
        await page.waitForTimeout(300);
        await shot(page, 'config-unfolded-dark');
      }
      const scroll = await noSideScroll(page);
      check(`${mode}: no horizontal page scroll`, scroll.page <= 0 && scroll.detail <= 0, scroll);
      check(`${mode}: no console error`, watch.errors.length === 0, watch.errors);
      await context.close();
    }
  } finally { H.stopServer(server.child); }
}

async function twinRun(browser) {
  for (const need of ['/home/bam/robot_components', '/home/bam/driver_moteus/src/driver_moteus']) {
    if (!H.fs.existsSync(need)) { console.log(`SKIP  the component twin: ${need} is not on this machine`); return; }
  }
  const root = H.fs.mkdtempSync(H.path.join(H.os.tmpdir(), 'sc-twin-'));
  const plugins = H.path.join(root, 'plugins');
  H.fs.mkdirSync(plugins);
  H.fs.copyFileSync(TWIN, H.path.join(plugins, 'moteus_twin.toml'));
  const server = await H.startServer(root, 'F1', {}, { plugins });
  try {
    const node = await waitConfig(server.base, 'host/can/11', 1);
    check('the component twin: its current_config arrives as config records with the component\'s tier', node && node.config.every((row) => row.applies === 'live') && node.config.some((row) => row.key === 'max_velocity'),
      node && node.config.map((row) => `${row.key}:${row.applies}`));
    for (const mode of ['light', 'dark']) {
      const context = await browser.newContext({ viewport: VIEW, colorScheme: mode });
      const page = await context.newPage();
      const watch = H.watchErrors(page, server.base);
      await H.open(page, server.base, 'host/can/11', 'state');
      await page.waitForFunction(() => document.querySelectorAll('.sc-state .sc-l').length > 3, null, { timeout: 20000 });
      const keys = await page.evaluate(() => [...document.querySelectorAll('.sc-l')].map((el) => el.dataset.scKey));
      if (mode === 'light') {
        check('the servo page: every field of its reading is a row (not only the panels\' few)', ['position', 'velocity', 'temperature', 'voltage', 'header.stamp'].every((k) => keys.includes(k)), keys);
        const units = await page.evaluate(() => (document.querySelector('[data-sc-key="position"] .sc-u') || {}).textContent);
        check('angles in degrees at display', units === '°', units);
      }
      await page.click('[data-sc-plot="position"]');
      await page.click('[data-sc-plot="temperature"]');
      await page.waitForTimeout(2500);
      await shot(page, `twin-state-${mode}`);
      await H.goTab(page, 'config');
      await page.waitForSelector('[data-sc-section="restart"]');
      const empty = await page.evaluate(() => document.querySelector('[data-sc-section="restart"] .sc-empty').textContent);
      if (mode === 'light') check('the twin declares no restart field: the section says so, naming the field', /declares no setting that waits for a restart/.test(empty), empty);
      await page.click('[data-sc-expand="config"]');
      await shot(page, `twin-config-${mode}`);
      const scroll = await noSideScroll(page);
      check(`twin ${mode}: no horizontal page scroll, no console error`, scroll.page <= 0 && scroll.detail <= 0 && watch.errors.length === 0, { scroll, errors: watch.errors });
      await context.close();
    }
  } finally { H.stopServer(server.child); }
}

(async () => {
  const browser = await chromium.launch({ executablePath: H.CHROME, headless: true });
  try {
    await fixtureRun(browser);
    if (!process.env.SKIP_TWIN) await twinRun(browser);
  } catch (error) {
    check('the run finished', false, String(error && error.stack || error));
  } finally { await browser.close(); }
  process.exit(H.summary());
})();
