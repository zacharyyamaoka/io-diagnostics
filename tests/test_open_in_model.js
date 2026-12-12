#!/usr/bin/env node
// The "Open in ▾" menu's model (io_diagnostics/web/open-in.js, window.IOOpenIn), with no page and no host: a node's `rerun` /
// `foxglove` fields (docs/api-v1.md) and the host's installed apps (GET /api/v1/viewers) -> the four targets, each enabled or
// disabled with its reason in words, and the default the main button runs. Written before the menu.
//
// Zach, 2026-12-12: "a open in rerun button easily avaliable on each page. that button can have like alittle drop down that gives
// the option to like open in rerun, rerun (local), foxglove (web) foxglove (local) and ideally it kinda intellgiently knows which ones
// to support default can be like foxglove local if its support"
//
//   /usr/bin/node /home/bam/bam_ws/src/core/io-monitor/tests/test_open_in_model.js
'use strict';

const path = require('path');

require(path.join(__dirname, '..', 'io_diagnostics', 'web', 'open-in.js'));
const M = globalThis.IOOpenIn;

let passed = 0, failed = 0;
function check(name, ok, detail = '') {
  if (ok) passed += 1; else failed += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(72)} ${ok ? '' : JSON.stringify(detail)}`);
}

const WS = 'ws://127.0.0.1:8765';
const FOX_URL = 'https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=ws%3A%2F%2F127.0.0.1%3A8765';
const GRPC = 'rerun+http://127.0.0.1:9877/proxy';
const RERUN_WEB = `http://127.0.0.1:9090/?url=${encodeURIComponent(GRPC)}`;
const BOTH = { foxglove_local: { available: true, why: '/snap/bin/foxglove-studio' }, rerun_local: { available: true, why: '/x/rerun' } };
const ORDER = ['foxglove_local', 'foxglove_web', 'rerun_local', 'rerun_web'];

const full = {
  path: 'host/usb1/port-1-3/usb-1-3/can/1',
  rerun: { url: 'http://127.0.0.1:9090/', grpc: GRPC, live: true, label: 'can1 on fdcanusb', tab: 'can1 (servo)', note: 'opens on self (CAN bus): click the can1 (servo) tab' },
  foxglove: { url: FOX_URL, ws: WS, live: true, label: 'can1 on fdcanusb', layout: '/tmp/layouts/can1.json', note: 'import its layout: /tmp/layouts/can1.json' },
};
const byId = (list) => Object.fromEntries(list.map((t) => [t.id, t]));

check('the module is loaded as window.IOOpenIn', M && typeof M.targets === 'function' && typeof M.pick === 'function' && typeof M.html === 'function', Object.keys(M || {}));

// ---- everything supported: four enabled, Foxglove (local) first -------------------------------------------------------------
{
  const list = M.targets(full, BOTH);
  check('four targets, in the preference order', list.map((t) => t.id).join() === ORDER.join(), list.map((t) => t.id));
  check('their names are the words Zach used', list.map((t) => t.name).join() === 'Foxglove (local),Foxglove (web),Rerun (local),Rerun (web)', list.map((t) => t.name));
  check('all four enabled', list.every((t) => t.enabled && !t.reason), list);
  check('default: Foxglove (local)', M.pick(list, null) === 'foxglove_local', M.pick(list, null));
  const t = byId(list);
  check('Foxglove (web) links the recorder\'s app.foxglove.dev URL', t.foxglove_web.href === FOX_URL, t.foxglove_web);
  check('Rerun (web) links the recorder\'s web viewer', t.rerun_web.href === 'http://127.0.0.1:9090/', t.rerun_web);
  check('local targets carry no href (the host opens them)', !t.foxglove_local.href && !t.rerun_local.href, [t.foxglove_local, t.rerun_local]);
  check('Rerun rows name the tab to click', /can1 \(servo\)/.test(t.rerun_web.hint) && /can1 \(servo\)/.test(t.rerun_local.hint), [t.rerun_web.hint, t.rerun_local.hint]);
  check('Foxglove rows name the layout file to import', /can1\.json/.test(t.foxglove_web.hint) && /can1\.json/.test(t.foxglove_local.hint), [t.foxglove_web.hint, t.foxglove_local.hint]);
  check('live is carried', t.foxglove_local.live === true && t.rerun_web.live === true, t);
}

// ---- the remembered pick wins while it can work ---------------------------------------------------------------------------------
{
  const list = M.targets(full, BOTH);
  check('a remembered Rerun (web) is the default', M.pick(list, 'rerun_web') === 'rerun_web', M.pick(list, 'rerun_web'));
  check('an unknown remembered id falls back to the order', M.pick(list, 'bogus') === 'foxglove_local', M.pick(list, 'bogus'));
  const noFox = M.targets({ ...full, foxglove: { absent: "Its data recorder has no Foxglove backend", start_cmd: 'lk start x --record rerun,foxglove' } }, BOTH);
  check('a remembered pick that cannot work now falls back to the first that can', M.pick(noFox, 'foxglove_web') === 'rerun_local', M.pick(noFox, 'foxglove_web'));
}

// ---- Foxglove not installed here: the row falls back to Foxglove's own "open in the desktop app" link (openIn=desktop), never the default --
{
  const apps = { foxglove_local: { available: false, why: 'Foxglove is not installed on this computer' }, rerun_local: BOTH.rerun_local };
  const t = byId(M.targets(full, apps));
  check('Foxglove (local) falls back to the web link with openIn=desktop', t.foxglove_local.enabled && t.foxglove_local.fallback
    && t.foxglove_local.href === `${FOX_URL}&openIn=desktop`, t.foxglove_local);
  check('the fallback says why in its hint', /not installed on this computer/.test(t.foxglove_local.hint) && /browser/i.test(t.foxglove_local.hint), t.foxglove_local.hint);
  check('default then Foxglove (web), not the fallback', M.pick(M.targets(full, apps), null) === 'foxglove_web', null);
  check('a remembered fallback pick is honoured', M.pick(M.targets(full, apps), 'foxglove_local') === 'foxglove_local', null);
}

// ---- a saved org layout (layout_id): both Foxglove targets open on it ------------------------------------------------------------
{
  const node = { ...full, foxglove: { ...full.foxglove, url: `${FOX_URL}&layoutId=uuid-can1`, layout_id: 'uuid-can1' } };
  const t = byId(M.targets(node, BOTH));
  check('layout_id: Foxglove (web) opens on the saved layout', t.foxglove_web.href.endsWith('&layoutId=uuid-can1'), t.foxglove_web);
  check('layout_id: the hint says the layout opens with it, not "import"', /saved layout/i.test(t.foxglove_web.hint) && !/import/i.test(t.foxglove_web.hint), t.foxglove_web.hint);
}

// ---- the installed-apps answer not here yet: local targets wait, web ones work -----------------------------------------------------
{
  const t = byId(M.targets(full, null));
  check('apps unknown: both local targets disabled, saying so', !t.foxglove_local.enabled && !t.rerun_local.enabled && /checking/i.test(t.foxglove_local.reason), t.foxglove_local);
  check('apps unknown: the default is Foxglove (web)', M.pick(M.targets(full, null), null) === 'foxglove_web', null);
}

// ---- the recorder streams Rerun only (the discovery doc's cell recorder: a web URL that carries its gRPC address) --------------
{
  const node = { path: 'host/usb6/port-6-1/usb-6-1', rerun: { url: RERUN_WEB, live: true, label: 'RealSense' },
    foxglove: { absent: "Not in the recorder's device list" } };
  const t = byId(M.targets(node, BOTH));
  check('no Foxglove stream: both Foxglove rows disabled with the stream\'s reason', !t.foxglove_local.enabled && !t.foxglove_web.enabled
    && /no recorder is streaming this device/i.test(t.foxglove_web.reason) && t.foxglove_local.reason === t.foxglove_web.reason, [t.foxglove_local, t.foxglove_web]);
  check('the gRPC address is read from the web viewer\'s ?url=', t.rerun_local.enabled && t.rerun_local.grpc === GRPC, t.rerun_local);
  check('default: Rerun (local)', M.pick(M.targets(node, BOTH), null) === 'rerun_local', null);
}

// ---- a Rerun web URL with no gRPC address: native viewer cannot connect --------------------------------------------------------------
{
  const node = { path: 'x', rerun: { url: 'http://127.0.0.1:9876/?entity=d405', live: true } };
  const t = byId(M.targets(node, BOTH));
  check('no gRPC address: Rerun (local) disabled, reason says so', !t.rerun_local.enabled && /gRPC/.test(t.rerun_local.reason), t.rerun_local);
  check('Rerun (web) still works', t.rerun_web.enabled && t.rerun_web.href === 'http://127.0.0.1:9876/?entity=d405', t.rerun_web);
}

// ---- nothing streams: all four shown, disabled, reasons in words; the main button stays (never hidden) ---------------------------------
{
  const cmd = '/x/lk stop d && /x/lk start d --record rerun,foxglove';
  const node = { path: 'host/usb5/port-5-1/usb-5-1', rerun: { absent: 'Its like_keras deployment runs without a data recorder', start_cmd: cmd },
    foxglove: { absent: 'Its like_keras deployment runs without a data recorder', start_cmd: cmd } };
  const list = M.targets(node, BOTH);
  check('nothing streams: four targets, none enabled', list.length === 4 && list.every((t) => !t.enabled && t.reason.length > 10), list);
  check('nothing streams: no default', M.pick(list, null) === null, M.pick(list, null));
  check('nothing streams: the fix command is carried', list.every((t) => t.cmd === cmd), list.map((t) => t.cmd));
  const html = M.html(node, BOTH, { remembered: null });
  check('html: the main button is drawn, disabled', /data-open-in-run/.test(html) && /<button[^>]*data-open-in-run[^>]*disabled/.test(html), html.slice(0, 300));
  check('html: four menu rows, all disabled', (html.match(/role="menuitem"/g) || []).length === 4 && (html.match(/role="menuitem"[^>]*aria-disabled="true"/g) || []).length === 4, html);
  check('html: the reason and its command are on the bar in words', /without a data recorder/.test(html) && html.includes('lk start d --record rerun,foxglove'), html);
}

// ---- no node fields at all (a part the recorder keeps no stream for) --------------------------------------------------------------
{
  const list = M.targets({ path: 'host' }, BOTH);
  check('no fields: four disabled targets with a reason', list.length === 4 && list.every((t) => !t.enabled && t.reason), list);
  check('null node: still four', M.targets(null, BOTH).length === 4, null);
}

// ---- the drawn split button ------------------------------------------------------------------------------------------------------
{
  const html = M.html(full, BOTH, { remembered: null });
  check('html: the main button says what it will do', />\s*Open in Foxglove \(local\)\s*</.test(html.replace(/<span[^>]*><\/span>/g, '')), html.slice(0, 400));
  check('html: the main button runs the default', /data-open-in-run="foxglove_local"/.test(html), html.slice(0, 300));
  check('html: a caret opens the menu (aria-haspopup, collapsed)', /data-open-in-caret[^>]*aria-haspopup="menu"[^>]*aria-expanded="false"/.test(html) || /aria-haspopup="menu"[^>]*data-open-in-caret[^>]*aria-expanded="false"/.test(html), html);
  check('html: the menu is closed until asked', /role="menu"[^>]*hidden/.test(html), html);
  check('html: four rows', (html.match(/role="menuitem"/g) || []).length === 4, html);
  check('html: the live dot is on', /io-open-dot on/.test(html), html);
  check('html: the web rows are links to a new tab without the opener', (html.match(/<a [^>]*role="menuitem"[^>]*target="_blank"[^>]*rel="noopener"/g) || []).length === 2, html);
  const web = M.html(full, BOTH, { remembered: 'rerun_web' });
  check('html: a remembered web pick makes the main control a link', /<a [^>]*data-open-in-run="rerun_web"[^>]*href="http:\/\/127\.0\.0\.1:9090\/"/.test(web), web.slice(0, 400));
  const open = M.html(full, BOTH, { remembered: null, menuOpen: true });
  check('html: menuOpen draws the menu open and the caret expanded', !/role="menu"[^>]*hidden/.test(open) && /aria-expanded="true"/.test(open), open);
}

console.log(`\n${passed}/${passed + failed} checks passed`);
process.exit(failed ? 1 : 0);
