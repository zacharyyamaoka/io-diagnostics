// The owner buttons' state machine (io_diagnostics/web/detail/owner-buttons.js): not running -> Start (Stop only after this page
// started it and it is up); running -> Detach / Attach; held by another process -> Start disabled with the why; a refused start shows
// its why inline. Zach, 2026-12-11: "if its not running then you get start/stop if it is running you get attach/detach".
//
//   node tests/test_owner_buttons.js
'use strict';
const path = require('path');
const assert = require('assert');

const answers = [];
const posted = [];
globalThis.fetch = async (url, options) => {
  if (options && options.method === 'POST') posted.push([url, JSON.parse(options.body)]);
  const next = answers.shift();
  assert(next, `an answer was planned for ${url}`);
  return { json: async () => next };
};
require(path.join(__dirname, '..', 'io_diagnostics', 'web', 'detail', 'owner-buttons.js'));
const { decide, press, refresh, html } = globalThis.IOOwnerButtons;
let checks = 0;
const labels = (shown) => (shown ? shown.buttons.map((b) => `${b.label}${b.disabled ? '(off)' : ''}`).join(' ') : null);
const eq = (actual, expected, what) => { assert.deepStrictEqual(actual, expected, what); checks += 1; };

const base = { device: 'usb:1209:2323:S1@1-3', name: 'usb:1209:2323:S1', address: null, pid: null, why: null, exit: 0, attached: true };
eq(labels(decide(null, {})), null, 'unknown yet: nothing');
eq(labels(decide({ device: null, why: 'no USB device at this row' }, {})), null, 'not a USB device: nothing');
eq(labels(decide({ ...base, state: 'refused', exit: 2 }, {})), null, 'the launcher does not know the device: nothing');
eq(labels(decide({ ...base, state: 'not-running' }, {})), 'Start Open in Rerun', 'not running: Start');
eq(labels(decide({ ...base, state: 'stopped' }, {})), 'Start Open in Rerun', 'stopped: Start');
eq(labels(decide({ ...base, state: 'running' }, {})), 'Detach Open in Rerun', 'running and read: Detach, no Stop (this page did not start it)');
eq(labels(decide({ ...base, state: 'running', attached: false }, {})), 'Attach Open in Rerun', 'running, detached: Attach');
eq(labels(decide({ ...base, state: 'running' }, { startedHere: true })), 'Detach Stop Open in Rerun', 'this page started it: Stop too');
eq(labels(decide({ ...base, state: 'not-running' }, { startedHere: true })), 'Start Open in Rerun', 'not up: no Stop even if started here');
const held = decide({ ...base, state: 'held-by-other', why: 'pid 4 (tview) is not a like_keras owner' }, {});
eq(labels(held), 'Start(off) Open in Rerun(off)', 'held by another: disabled');
eq(held.buttons[0].title, 'pid 4 (tview) is not a like_keras owner', 'its tooltip is the why');
eq(labels(decide({ ...base, state: 'running' }, { busy: true })), 'Detach(off) Open in Rerun(off)', 'busy: disabled while a press runs');
eq(decide({ ...base, state: 'not-running' }, { why: 'start refused: no permission' }).why, 'start refused: no permission', 'a refusal shows inline');

// WHY (Zach, 2026-12-11): a person reads "deployment", never "owner"
for (const state of ['not-running', 'running', 'held-by-other', 'refused', 'stopped']) {
  for (const attached of [true, false]) {
    const shown = decide({ ...base, state, attached, why: null }, { startedHere: true });
    eq(/owner/i.test(JSON.stringify(shown)), false, `no "owner" in what ${state} shows`);
  }
}

(async () => {
  const row = 'host/usb1/port-1-3/usb-1-3';
  // a press of Start that is refused: the why stays inline, Start stays
  answers.push({ ...base, state: 'not-running' });
  await refresh(row);
  answers.push({ ...base, state: 'refused', why: 'owner exited 1: permission denied', exit: 11 }, { ...base, state: 'not-running' });
  await press(row, 'start');
  eq(posted.pop(), ['/api/v1/deployments/start', { device: base.device }], 'Start posts the device key');
  let drawn = html(row);
  assert(drawn.includes('start refused: owner exited 1: permission denied') && drawn.includes('>Start<')); checks += 1;
  // a press of Start that starts it: Detach and Stop
  answers.push({ ...base, state: 'started', pid: 9, exit: 0 }, { ...base, state: 'running', pid: 9 });
  await press(row, 'start');
  drawn = html(row);
  assert(drawn.includes('>Detach<') && drawn.includes('>Stop<') && !drawn.includes('refused')); checks += 1;
  // Detach posts the row, never the device, and the owner keeps running
  answers.push({ device: base.device, attached: false }, { ...base, state: 'running', pid: 9, attached: false });
  await press(row, 'detach');
  eq(posted.pop(), ['/api/v1/deployments/detach', { path: row }], 'Detach posts the row');
  drawn = html(row);
  assert(drawn.includes('>Attach<') && drawn.includes('>Stop<')); checks += 1;
  // Stop: back to Start, and Stop goes away
  answers.push({ ...base, state: 'stopped' }, { ...base, state: 'not-running' });
  await press(row, 'stop');
  eq(posted.pop(), ['/api/v1/deployments/stop', { device: base.device }], 'Stop posts the device key');
  drawn = html(row);
  assert(drawn.includes('>Start<') && !drawn.includes('>Stop<')); checks += 1;
  // Open in Rerun posts the row (a board's row picks its part on the host) and says where it opened; a refusal shows inline
  answers.push({ state: 'opened', opened: 'native', web_url: 'http://127.0.0.1:9932/?url=x', grpc_url: 'rerun+http://127.0.0.1:9931/proxy' },
    { ...base, state: 'running', pid: 9 });
  await press(row, 'rerun');
  eq(posted.pop(), ['/api/v1/deployments/rerun', { path: row }], 'Open in Rerun posts the row');
  drawn = html(row);
  assert(drawn.includes('Opened in Rerun') && drawn.includes('http://127.0.0.1:9932/?url=x')); checks += 1;
  answers.push({ refused: 'LaunchRefused', why: 'held by pid 3212 (python)' }, { ...base, state: 'running', pid: 9 });
  await press(row, 'rerun');
  drawn = html(row);
  assert(drawn.includes('Open in Rerun refused: held by pid 3212 (python)') && !drawn.includes('Opened in Rerun')); checks += 1;
  assert.strictEqual(answers.length, 0, 'every planned answer was asked for');
  console.log(`PASS owner buttons: ${checks} checks`);
})().catch((error) => { console.error(error); process.exit(1); });
