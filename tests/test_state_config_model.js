// The tree view's model (web/detail/state-config.js, docs/peps/0023), without a browser: the folder tree, V5's fuzzy dot-segment
// search, V3's go-to-path suggestions, the live / restart split from `applies` (absent = live), the State rows a contract reading
// flattens to, the plot toggle and the sparkline column (drawn), all from generic records (no driver or key name in the code).
//
//   node tests/test_state_config_model.js
'use strict';

const path = require('path');

globalThis.localStorage = (() => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) }; })();
require(path.join(__dirname, '..', 'io_diagnostics', 'web', 'detail', 'contract-page.js'));
require(path.join(__dirname, '..', 'io_diagnostics', 'web', 'detail', 'state-config.js'));
const SC = globalThis.IOStateConfig;

let passed = 0, failed = 0;
function check(name, ok, detail = '') {
  if (ok) passed += 1; else failed += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(70)} ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`);
}
const keys = ['servo.pid_position.kp', 'servo.pid_position.kd', 'servo.max_current_A', 'servo.pwm_rate_hz', 'motor_position.sources.0.type',
  'motor_position.sources.0.cpr', 'id.id', 'plain'];
const rows = keys.map((key) => ({ key, segs: key.split('.') }));

// ---- the tree ----
const top = SC.tree(rows);
check('folders from dot paths, folders first in natural order, leaves at the top level', top.children.map((c) => c.name).join() === 'id,motor_position.sources.0,servo' && top.rows.map((r) => r.key).join() === 'plain',
  top.children.map((c) => c.name));
check('a chain of single-folder folders is one row (motor_position.sources.0)', top.children[1].path === 'motor_position.sources.0' && top.children[1].count === 2);
check('counts are recursive', top.count === keys.length && top.children[2].count === 4, top.children[2].count);

// ---- V5 fuzzy search ----
const fuzzy = (q) => keys.filter(SC.matcher(q));
check('"pid kp" -> servo.pid_position.kp (words in dot segments, in order)', fuzzy('pid kp').join() === 'servo.pid_position.kp', fuzzy('pid kp'));
check('"pid.kd" works with a dot too', fuzzy('pid.kd').join() === 'servo.pid_position.kd');
check('the order of the words matters ("kp pid" finds nothing)', fuzzy('kp pid').length === 0);
check('an empty query is no filter', SC.matcher('  ') === null);

// ---- V3 go-to-path ----
const sugg = SC.suggestions('servo.p', rows).list.map((s) => s.path);
check('suggestions: paths that start with the text first, a folder before what is in it', sugg[0] === 'servo.pid_position' && sugg.includes('servo.pwm_rate_hz'), sugg);
const folder = SC.suggestions('motor', rows).list[0];
check('a folder suggestion carries its size', folder.folder && folder.count === 2, folder);

// ---- applies ----
check('applies: "restart" is restart, anything else (or absent) is live', SC.applies({ applies: 'restart' }) === 'restart' && SC.applies({}) === 'live' && SC.applies({ applies: 'live' }) === 'live' && SC.applies({ applies: 'soon' }) === 'live');
const detail = { config: [{ key: 'a.x', value: 1, applies: 'restart' }, { key: 'a.y', value: 2 }, { key: 'b', value: 3, applies: 'live' }] };
const cfg = SC.configRows(detail, null);
check('configRows keeps every record, absent applies reads live', cfg.length === 3 && cfg.filter((r) => SC.applies(r) === 'live').map((r) => r.key).join() === 'a.y,b');
const page = { contract_page: { page: { sections: [{ title: 'Settings', panels: [{ kind: 'settings_form', source: 'settings', fields: [{ path: 'b' }, { path: 'watchdog' }, { path: 'rate' }] }] }] } }, config: detail.config };
const settings = { b: 3, watchdog: 0.1, rate: 30, header: { meta: { apply: JSON.stringify({ watchdog: 'live', rate: 'restart' }) } } };
const merged = SC.configRows(page, settings);
check('a contract settings field no record carries is a read-only row, with the tier the config declares', merged.length === 5
  && merged.find((r) => r.key === 'rate').applies === 'restart' && merged.find((r) => r.key === 'watchdog').applies === 'live' && !merged.find((r) => r.key === 'rate').writable,
  merged.map((r) => `${r.key}:${r.applies}`));
const st = SC.cfgStatus({ key: 'k', value: 2, stored: 1, default: 1, expected: 3, applies: 'restart' });
check('a restart setting that is not saved is pending; ≠ default and ≠ expected are its own marks', st.unsaved && st.pending && st.nonDefault && st.differs, st);

// ---- State rows from a contract reading ----
const cp = { value: { name: ['hinge'], position: [0.5], velocity: [0, 1], temperature: [30], header: { stamp: 1765380000, frame_id: '' }, image: { shape: [480, 640], dtype: 'uint8' } },
  page: { sections: [{ panels: [{ kind: 'plot', source: 'state', fields: [{ path: 'position', unit: 'rad' }, { path: 'velocity', unit: 'rad/s' }] }] }] } };
const live = { reading: cp, now: 100, series: { position: [[98, [0.4]], [99, [0.5]]], velocity: [[99, [0, 1]]] } };
const state = SC.rowsFromReading(cp, live);
const byKey = Object.fromEntries(state.map((r) => [r.key, r]));
check('a one-element array is its value, a short one a row per element', 'position' in byKey && 'velocity.0' in byKey && 'velocity.1' in byKey && byKey.name.text === 'hinge', Object.keys(byKey));
check('angles in degrees at display (rad -> °), the series converted too', byKey.position.shownUnit === '°' && Math.abs(byKey.position.points[1][1] - 0.5 * 180 / Math.PI) < 1e-9, byKey.position);
check('a stamp reads as a time of day and is not plotted', /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(byKey['header.stamp'].text) && !byKey['header.stamp'].numeric);
check('an array summary (an image) is one row', byKey.image && !byKey['image.shape'], Object.keys(byKey));
check('readingFields asks for every plottable field, never a text or an image', SC.readingFields(cp).sort().join() === 'header.stamp,position,temperature,velocity', SC.readingFields(cp));

// ---- State rows from Measurements ----
const groups = [{ name: 'motor', rows: [{ key: 'position', value: 0.25, unit: 'rev', level: 'ok' }, { key: 'temperature', value: 81, unit: 'Cel', level: 'error', error_high: 80 }] },
  { name: 'bus', rows: [{ key: 'voltage', value: 24, unit: 'V' }] }];
const measured = SC.rowsFromGroups(groups, new Map([['motor\u0001position', [[1, 0.2], [2, 0.25]]]]));
check('several groups: each is a top folder', measured.map((r) => r.key).join() === 'motor.position,motor.temperature,bus.voltage');
check('revolutions read in degrees too', measured[0].shownUnit === '°' && measured[0].text === '90', measured[0]);
const sum = SC.summary(measured);
check('the one-line answer names the worst field in words', /✖ 1 error — motor\.temperature = 81 °C/.test(sum.text) && sum.key === 'motor.temperature', sum.text);
check('all within limits says so', /All 1 field within their limits/.test(SC.summary([measured[1].level === 'error' ? { ...measured[1], level: 'ok' } : measured[1]]).text));

// ---- drawn: the sparkline column toggles, a field joins the plot ----
const h = { esc: (t) => String(t) };
const env = { h, path: 'p', kind: 'servo', rows: measured, now: 2, live: '', blocks: '' };
SC.UI.sparks = true;
const on = SC.stateHtml(env);
SC.UI.sparks = false;
const off = SC.stateHtml(env);
check('the sparkline column: drawn when on, gone when off', /class="sc-state sparks"/.test(on) && /<svg class="sc-spark"/.test(on) && !/<svg class="sc-spark"/.test(off) && !/sc-state sparks/.test(off));
check('nothing plotted: the plot pane says how', /Click a number in the tree/.test(off));
SC.UI.plotted.set('servo', ['motor.position']);
const plotted = SC.stateHtml(env);
check('a plotted field: its line in the chart, its legend row, × on its tree row', /<path d="M[^"]+" stroke="var\(--sc-s1\)"/.test(plotted) && /data-sc-reveal="motor.position"/.test(plotted) && /data-sc-plot="motor.position"[^>]*>×/.test(plotted));

// a composite's value that is a child's: "↳ <the child's name>" links to it (composition-v1 §5), a path the tree does not know is text
const composite = SC.rowsFromGroups([{ name: '', rows: [{ key: 'joint1.angle', value: 0.1, unit: 'rad', source: { path: 'host/can/1', key: 'position' } },
  { key: 'ee.x', value: 0.2, unit: 'm' }, { key: 'joint2.angle', value: 0.3, unit: 'rad', source: { path: 'host/can/9', key: 'position' } }] }], new Map());
const linked = SC.stateHtml({ h, path: 'arm', kind: 'arm', rows: composite, now: 0, childName: (p) => (p === 'host/can/1' ? 'CAN 1' : null) });
check('a child\'s value links to it by name; an unknown child is plain text; own maths carries none',
  /<a class="link sc-src" data-go="host\/can\/1"[^>]*>↳ CAN 1<\/a>/.test(linked) && /<span class="sc-src sc-faint"[^>]*>↳ 9<\/span>/.test(linked) && (linked.match(/sc-src/g) || []).length === 2);

console.log(`\n${passed}/${passed + failed} checks passed`);
process.exit(failed ? 1 : 0);
