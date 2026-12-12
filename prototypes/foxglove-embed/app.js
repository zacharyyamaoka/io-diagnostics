// RobotDx v1 Foxglove embed demo: RobotDx's device list on the left, the selected device's own data-recorder WebSocket in
// an embedded Foxglove viewer on the right, in that device type's layout (serve.py /demo/layout, layouts.py).
//
// Two viewers, one layout document (docs/peps/0027):
// - "foxglove": the official embed (@foxglove/embed, vendored). The PARENT page owns the WebSocket (parent-owned live
//   transport) and tunnels frames to the iframe: Chrome's Local Network Access never sees embed.foxglove.dev open a
//   loopback socket, and this page sees every frame (the v2 seam: custom panels on the same connection). Needs the org's
//   sign-in inside the iframe.
// - "lichtblick": Lichtblick's static build served from this origin (no account, no network); ?layoutUrl= injects the layout.
import { FoxgloveViewer } from './vendor/foxglove-embed/index.js';

const $ = (id) => document.getElementById(id);
const store = { get: (k, d) => { try { return localStorage.getItem(k) ?? d; } catch (_) { return d; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch (_) { /* private window: remembered for this visit only */ } } };
const params = new URLSearchParams(location.search);
const state = { devices: [], selected: params.get('device') || store.get('fe.device', ''), viewer: null, ws: null, tap: null };
$('viewer-kind').value = params.get('viewer') || store.get('fe.viewer', 'foxglove');
$('org').value = params.get('org') || store.get('fe.org', '');

// WHY a draggable splitter, width remembered: every boundary in a UI of Zach's is draggable (feedback_resizable_panels)
const app = $('app');
app.style.setProperty('--left', `${store.get('fe.left', '300')}px`);
$('splitter').addEventListener('pointerdown', (down) => {
  down.preventDefault();
  const move = (e) => { const w = Math.max(180, Math.min(600, e.clientX)); app.style.setProperty('--left', `${w}px`); store.set('fe.left', String(w)); };
  const up = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', up); };
  addEventListener('pointermove', move); addEventListener('pointerup', up);
});

function typeOf(device) { return device.icon || 'device'; }

function renderList() {
  const list = $('devices');
  list.replaceChildren(...state.devices.map((device) => {
    const li = document.createElement('li');
    li.setAttribute('role', 'option');
    li.dataset.path = device.path;
    li.setAttribute('aria-selected', String(device.path === state.selected));
    const status = device.ws ? `<span class="live">● live</span> · ${device.ws}` : `<span class="absent">○ ${device.absent || 'no recorder'}</span>`;
    li.innerHTML = `<span class="name"></span><span class="meta">${status}</span>`;
    li.querySelector('.name').textContent = device.label;
    if (!device.ws && device.start_cmd) {
      const code = document.createElement('code'); code.textContent = device.start_cmd; li.querySelector('.meta').append(code);
    }
    li.addEventListener('click', () => select(device.path));
    return li;
  }));
}

async function refresh() {
  try {
    const answer = await (await fetch('/demo/devices', { cache: 'no-store' })).json();
    const before = JSON.stringify(state.devices.map((d) => [d.path, d.ws]));
    state.devices = answer.devices || [];
    if (JSON.stringify(state.devices.map((d) => [d.path, d.ws])) !== before) renderList();
    const current = state.devices.find((d) => d.path === state.selected);
    if (current && current.ws && state.ws && current.ws !== state.ws) select(current.path);  // a restarted deployment: new port
  } catch (error) { console.warn('devices', error); }
}

function close() {
  if (state.viewer && state.viewer.destroy) state.viewer.destroy();
  state.viewer = null;
  $('viewer').replaceChildren();
  clearInterval(state.tapTimer); $('tap').textContent = '';
}

// The parent-owned transport: a real WebSocket to the device's recorder, frames handed to the viewer as they come.
// Each binary data frame is counted per channel here (window.FoxgloveTap), proving the parent sees the stream (v2).
function parentTransport({ url, protocols, onOpen, onMessage, onError, onClose }) {
  const ws = new WebSocket(url, protocols);
  ws.binaryType = 'arraybuffer';
  const tap = window.FoxgloveTap = { url, frames: 0, bytes: 0, since: performance.now() };
  ws.onopen = () => onOpen(ws.protocol);
  ws.onmessage = (event) => {
    if (typeof event.data !== 'string') { tap.frames += 1; tap.bytes += event.data.byteLength; }
    onMessage(event.data);
  };
  ws.onerror = () => onError(new Error(`WebSocket ${url} failed`));
  ws.onclose = (event) => onClose({ code: event.code, reason: event.reason, wasClean: event.wasClean });
  return { send: (data) => ws.send(data), close: () => ws.close() };
}

function showTap() {
  state.tapTimer = setInterval(() => {
    const tap = window.FoxgloveTap; if (!tap) return;
    const s = (performance.now() - tap.since) / 1000;
    $('tap').textContent = `this page relays ${(tap.frames / s).toFixed(1)} msg/s · ${(tap.bytes / s / 1e6).toFixed(2)} MB/s`;
    tap.frames = 0; tap.bytes = 0; tap.since = performance.now();
  }, 1000);
}

async function select(path) {
  state.selected = path; store.set('fe.device', path);
  for (const li of document.querySelectorAll('#devices li')) li.setAttribute('aria-selected', String(li.dataset.path === path));
  const device = state.devices.find((d) => d.path === path);
  close();
  $('title').textContent = device ? device.label : path;
  window.EmbedSelectAt = performance.timeOrigin + performance.now();  // the bench's t0 when it clicks
  if (!device || !device.ws) {
    $('viewer').innerHTML = '<div id="empty">This device has no running deployment with a Foxglove recorder. Start it with the command under its row.</div>';
    state.ws = null; return;
  }
  state.ws = device.ws;
  const answer = await (await fetch(`/demo/layout?path=${encodeURIComponent(path)}`, { cache: 'no-store' })).json();
  if (answer.error) { $('viewer').innerHTML = `<div id="empty">${answer.error}</div>`; return; }
  $('title').textContent = `${device.label} · ${answer.kind}`;
  const appLink = $('open-app');
  appLink.href = `https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=${encodeURIComponent(answer.ws)}`; appLink.hidden = false;
  const kind = $('viewer-kind').value;
  if (kind === 'lichtblick') {
    const name = `robotdx-${answer.kind}-${path.split('/').pop()}`;
    const layoutUrl = `${location.origin}/demo/layouts/${name}.json?path=${encodeURIComponent(path)}`;
    const frame = document.createElement('iframe');
    frame.title = 'Lichtblick';
    frame.src = `/lichtblick/?ds=foxglove-websocket&ds.url=${encodeURIComponent(answer.ws)}&layoutUrl=${encodeURIComponent(layoutUrl)}`;
    $('viewer').append(frame);
    return;
  }
  state.viewer = new FoxgloveViewer({
    parent: $('viewer'),
    orgSlug: $('org').value.trim() || undefined,
    colorScheme: 'auto',
    initialDataSource: { type: 'live', protocol: 'foxglove-websocket', url: answer.ws, transport: parentTransport },
    // WHY one storage key per device type: the embed keeps layouts in its own storage; force re-applies ours each time
    initialLayoutParams: { storageKey: `robotdx-${answer.kind}`, opaqueLayout: answer.layout, force: true },
  });
  showTap();
}

$('viewer-kind').addEventListener('change', () => { store.set('fe.viewer', $('viewer-kind').value); $('org-label').hidden = $('viewer-kind').value !== 'foxglove'; if (state.selected) select(state.selected); });
$('org').addEventListener('change', () => { store.set('fe.org', $('org').value.trim()); if (state.selected && $('viewer-kind').value === 'foxglove') select(state.selected); });
$('org-label').hidden = $('viewer-kind').value !== 'foxglove';

await refresh();
if (state.selected && state.devices.some((d) => d.path === state.selected)) select(state.selected);
setInterval(refresh, 3000);
