#!/usr/bin/env node
// Bidirectional proof: a Publish panel INSIDE the embedded viewer writes a harmless camera setting, and the device's own
// deployment reads it back. Headless Chrome; the readback comes from an independent second client of the same recorder.
//
//   node prototypes/foxglove-embed/prove_publish.js '{"base": "http://127.0.0.1:8830", "path": "host/usb1/port-1-2/usb-1-2", "value": {"exposure_time": 0.010}, "restore": {"exposure_time": 0.025}, "shots": "/tmp/pub"}'
//
// Only `set_config` of a camera is writable from a client (like_keras A91, record.toml foxglove_client_publish); this
// script refuses any other topic, and a CAN bus deployment advertises no writable input at all.
'use strict';

const PLAYWRIGHT = process.env.IO_DIAG_PLAYWRIGHT || '/home/bam/aruco-studio/web/node_modules/playwright';
const { chromium } = require(PLAYWRIGHT);

function configWatch(url, pictures) {
  const seen = [];
  const channels = {};
  const ws = new WebSocket(url, ['foxglove.sdk.v1']);
  ws.binaryType = 'arraybuffer';
  ws.onmessage = (event) => {
    if (typeof event.data === 'string') {
      const m = JSON.parse(event.data);
      if (m.op !== 'advertise') return;
      const wanted = m.channels.filter((c) => (/\.(current_config|response|log)$/.test(c.topic) || pictures.includes(c.topic)) && !channels[c.id]);
      for (const c of wanted) channels[c.id] = c;
      if (wanted.length) ws.send(JSON.stringify({ op: 'subscribe', subscriptions: wanted.map((c) => ({ id: c.id, channelId: c.id })) }));
      return;
    }
    const bytes = new Uint8Array(event.data);
    const channel = channels[new DataView(event.data).getUint32(1, true)];
    if (!channel) return;
    if (/\.(response|log)$/.test(channel.topic)) {
      const text = channel.schemaName === 'foxglove.Log' ? Buffer.from(bytes.subarray(13)).toString('latin1').replace(/[^\x20-\x7e]+/g, ' ').trim()
        : JSON.parse(Buffer.from(bytes.subarray(13)).toString());
      seen.push({ at: Date.now(), topic: channel.topic, said: text });
    } else if (channel.topic.endsWith('current_config')) {
      const config = JSON.parse(Buffer.from(bytes.subarray(13)).toString());
      delete config.header;
      seen.push({ at: Date.now(), topic: channel.topic, config });
    } else {
      seen.push({ at: Date.now(), topic: channel.topic, bytes: bytes.length });
    }
  };
  return { seen, close: () => ws.close() };
}

async function publish(frame, value) {
  const editor = frame.locator('[data-testid^="panel-mouseenter-container Publish!"] textarea').first();
  await editor.fill(JSON.stringify({ _type: 'sensor/CameraConfig', ...value }, null, 2));
  const sentAt = Date.now();
  await frame.locator('[data-testid^="panel-mouseenter-container Publish!"] button', { hasText: 'Send to the camera' }).first().click();
  return sentAt;
}

const summary = (seen, from, to) => {
  const pictures = {};
  let config = null; const said = {};
  for (const item of seen) {
    if (item.at < from || item.at > to) continue;
    if (item.config) config = item.config;
    else if (item.said) (said[item.topic] ||= []).push(item.said);
    else { const p = pictures[item.topic] ||= { messages: 0, bytes: 0 }; p.messages += 1; p.bytes += item.bytes; }
  }
  for (const p of Object.values(pictures)) p.mean_kB = Math.round(p.bytes / p.messages / 1024);
  return { config, pictures, said };
};

(async () => {
  const opts = JSON.parse(process.argv[2]);
  const layout = await (await fetch(`${opts.base}/demo/layout?path=${encodeURIComponent(opts.path)}`)).json();
  if (layout.error) throw new Error(layout.error);
  const topic = Object.values(layout.layout.configById).map((c) => c.topicName).find(Boolean);
  if (topic !== 'outside.set_config') throw new Error(`refused: the layout's Publish topic is ${topic}, not outside.set_config`);
  // WHY only the layout's own pictures: subscribing to a camera's raw frame too would make the recorder encode 6 MB frames
  const images = Object.values(layout.layout.configById).map((c) => c.imageMode && c.imageMode.imageTopic).filter(Boolean);
  const watch = configWatch(layout.ws, images);
  const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', headless: true, args: ['--no-first-run'] });
  const out = { path: opts.path, ws: layout.ws, topic, value: opts.value };
  try {
    const page = await browser.newPage({ viewport: { width: 1500, height: 900 } });
    await page.goto(`${opts.base}/?viewer=lichtblick&device=${encodeURIComponent(opts.path)}`);
    await page.waitForTimeout(8000);
    const frame = page.frames().find((f) => f.url().includes('/lichtblick/'));
    const before = Date.now();
    if (opts.shots) await page.screenshot({ path: `${opts.shots}-before.png` });
    const sentAt = await publish(frame, opts.value);
    await page.waitForTimeout(opts.waitMs || 5000);
    if (opts.shots) await page.screenshot({ path: `${opts.shots}-after.png` });
    out.before = summary(watch.seen, before - 4000, sentAt);
    out.after = summary(watch.seen, sentAt, Date.now());
    const changed = watch.seen.find((item) => item.at > sentAt && item.config && Object.entries(opts.value).every(([k, v]) => item.config[k] === v));
    out.readback_ms = changed ? changed.at - sentAt : null;
    if (opts.restore) {
      const restoredAt = await publish(frame, opts.restore);
      await page.waitForTimeout(3000);
      const back = watch.seen.find((item) => item.at > restoredAt && item.config && Object.entries(opts.restore).every(([k, v]) => item.config[k] === v));
      out.restored = opts.restore; out.restore_readback_ms = back ? back.at - restoredAt : null;
      if (opts.shots) await page.screenshot({ path: `${opts.shots}-restored.png` });
    }
  } catch (error) {
    out.error = String(error && error.stack || error);
  } finally {
    watch.close();
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
