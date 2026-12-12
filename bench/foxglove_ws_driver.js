#!/usr/bin/env node
// A raw Foxglove WebSocket client in headless Chrome (never a visible window): connects straight to a deployment's data
// recorder (like_keras A82/A85/A90; ws://127.0.0.1:<port>), subscribes to the channels asked for, paints each picture on a
// canvas the way Foxglove's Image panel does (newest only, one per animation frame), and prints ONE JSON object.
//
//   node bench/foxglove_ws_driver.js '{"ws": "ws://127.0.0.1:39143", "topics": {"color": "owner.part.current_state"}, "seconds": 10}'
//
// No RobotDx and no Python between the deployment and the page: this measures the Foxglove path itself
// (tools/bench_foxglove_ws.py drives it; tests/test_acceptance_foxglove_latency.py's thresholds judge it).
//
// Per stream (a key of `topics`):
// - first_paint_ms: from `new WebSocket` (the click: a viewer opening the device) to the first picture painted;
// - painted_fps: pictures painted per second over the window (after the first);
// - latency samples: capture stamp (the message's own timestamp, host clock, unix ms) to the animation frame that shows
//   it (performance.timeOrigin + now in that frame's callback), one per painted picture;
// - received: messages received per second (what the server sent, painted or not).
// A JSON channel (a board's state) is "painted" when its text is put in the page; its stamp is the message's header.stamp
// (or `stamp_field`, dotted), seconds.
'use strict';

const PLAYWRIGHT = process.env.IO_DIAG_PLAYWRIGHT || '/home/bam/aruco-studio/web/node_modules/playwright';
const { chromium } = require(PLAYWRIGHT);

function client(opts) {
  // Runs in the page. Plain JS: protobuf decoded by hand (the oracle stays outside foxglove-sdk).
  const B = window.__fx = { opened: 0, streams: {}, channels: {}, errors: [] };
  const byTopic = {};
  for (const [name, topic] of Object.entries(opts.topics)) {
    byTopic[topic] = name;
    const canvas = document.createElement('canvas');
    canvas.id = `c-${name}`;
    canvas.style.cssText = 'width:680px;margin:4px;border:1px solid #888';
    document.body.appendChild(canvas);
    const text = document.createElement('pre');
    text.id = `t-${name}`;
    document.body.appendChild(text);
    B.streams[name] = { first: null, painted: [], received: [], latency: [], pending: null, canvas, text, size: null };
  }
  function varint(view, at) {
    let value = 0, shift = 0, byte;
    do { byte = view[at.i++]; value += (byte & 0x7f) * Math.pow(2, shift); shift += 7; } while (byte >= 0x80);
    return value;
  }
  function fields(bytes) {
    const out = {}, at = { i: 0 };
    while (at.i < bytes.length) {
      const key = varint(bytes, at), number = Math.floor(key / 8), wire = key & 7;
      if (wire === 0) out[number] = varint(bytes, at);
      else if (wire === 2) { const size = varint(bytes, at); out[number] = bytes.subarray(at.i, at.i + size); at.i += size; }
      else if (wire === 5) {  // fixed32: foxglove.RawImage's width, height and step
        out[number] = (bytes[at.i] | (bytes[at.i + 1] << 8) | (bytes[at.i + 2] << 16)) + bytes[at.i + 3] * 16777216; at.i += 4;
      } else if (wire === 1) at.i += 8; else break;
    }
    return out;
  }
  function stampMs(f) {
    if (!f[1]) return null;
    const t = fields(f[1]);
    return (t[1] || 0) * 1000 + (t[2] || 0) / 1e6;
  }
  const decoder = new TextDecoder();
  function paint(name, s) {
    const job = s.pending;
    s.pending = null;
    if (!job) return;
    const draw = (done) => {
      requestAnimationFrame(() => {  // the frame that shows it
        const now = performance.timeOrigin + performance.now();
        if (s.first === null) s.first = now - B.opened;
        s.painted.push(now);
        if (job.stamp) s.latency.push(now - job.stamp);
        if (done) done();
      });
    };
    if (job.kind === 'raw') {
      // WHY WebGL, not a per-pixel JS loop: a 640x480 picture is 0.9-1.2 MB; converting it to RGBA in JS on the page's
      // one thread held the WebSocket's messages back (10 of 29 a second, seconds behind, at load 140). The GPU takes
      // the bytes as they are (texImage2D), as Foxglove's own image rendering does.
      const f = job.f, width = f[2] || 0, height = f[3] || 0, encoding = decoder.decode(f[4] || new Uint8Array()),
        data = f[6] || new Uint8Array();
      if (!width || !height) return;
      const gl = s.gl || (s.gl = setup(s.canvas));
      if (s.canvas.width !== width || s.canvas.height !== height) { s.canvas.width = width; s.canvas.height = height; gl.viewport(0, 0, width, height); }
      upload(gl, encoding, width, height, data);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
      s.size = [width, height, encoding];
      draw();    } else if (job.kind === 'jpeg') {
      s.busy = true;
      const data = job.f[2], format = decoder.decode(job.f[3] || new Uint8Array()) || 'jpeg';
      createImageBitmap(new Blob([data], { type: `image/${format}` })).then((bitmap) => {
        const c = s.canvas;
        if (c.width !== bitmap.width || c.height !== bitmap.height) { c.width = bitmap.width; c.height = bitmap.height; s.ctx = c.getContext('2d'); }
        s.ctx.drawImage(bitmap, 0, 0);
        bitmap.close();
        s.size = [c.width, c.height, format];
        draw(() => { s.busy = false; if (s.pending) paint(name, s); });
      }).catch((e) => { s.busy = false; B.errors.push(String(e)); });
    } else {
      s.text.textContent = job.text;
      draw();
    }
  }
  const SHADERS = {
    rgb: 'out vec4 o; void main(){ o = vec4(texelFetch(t, ivec2(gl_FragCoord.x, H - 1.0 - gl_FragCoord.y), 0).rgb, 1.0); }',
    bgr: 'out vec4 o; void main(){ o = vec4(texelFetch(t, ivec2(gl_FragCoord.x, H - 1.0 - gl_FragCoord.y), 0).bgr, 1.0); }',
    mono: 'out vec4 o; void main(){ float g = texelFetch(t, ivec2(gl_FragCoord.x, H - 1.0 - gl_FragCoord.y), 0).r; o = vec4(g, g, g, 1.0); }',
    u16: 'out vec4 o; void main(){ uint v = texelFetch(u, ivec2(gl_FragCoord.x, H - 1.0 - gl_FragCoord.y), 0).r; float g = v == 0u ? 0.0 : 1.0 - min(float(v) / 2000.0, 1.0); o = vec4(g, g, g, 1.0); }',
    f32: 'out vec4 o; void main(){ float v = texelFetch(t, ivec2(gl_FragCoord.x, H - 1.0 - gl_FragCoord.y), 0).r; float g = v <= 0.0 ? 0.0 : 1.0 - min(v / 2.0, 1.0); o = vec4(g, g, g, 1.0); }',
  };
  function setup(canvas) {
    const gl = canvas.getContext('webgl2', { preserveDrawingBuffer: true });
    gl.programs = {};
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, gl.texture);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    return gl;
  }
  function program(gl, kind) {
    if (gl.programs[kind]) return gl.programs[kind];
    const head = '#version 300 es\nprecision highp float; precision highp int; precision highp usampler2D; uniform sampler2D t; uniform usampler2D u; uniform float H;\n';
    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, '#version 300 es\nin vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }');
    gl.compileShader(vs);
    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, head + SHADERS[kind]);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) B.errors.push(gl.getShaderInfoLog(fs));
    const prog = gl.createProgram();
    gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
    const at = gl.getAttribLocation(prog, 'p');
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
    return (gl.programs[kind] = prog);
  }
  function upload(gl, encoding, width, height, data) {
    const kinds = { rgb8: ['rgb', gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, 1], bgr8: ['bgr', gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, 1],
      mono8: ['mono', gl.R8, gl.RED, gl.UNSIGNED_BYTE, 1], '8UC1': ['mono', gl.R8, gl.RED, gl.UNSIGNED_BYTE, 1],
      '16UC1': ['u16', gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, 2], mono16: ['u16', gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, 2],
      '32FC1': ['f32', gl.R32F, gl.RED, gl.FLOAT, 4] };
    const [kind, internal, format, type, bytes] = kinds[encoding] || kinds.mono8;
    const prog = program(gl, kind);
    gl.useProgram(prog);
    gl.uniform1f(gl.getUniformLocation(prog, 'H'), height);
    gl.uniform1i(gl.getUniformLocation(prog, kind === 'u16' ? 'u' : 't'), 0);
    // WHY a copy only when misaligned: a typed view needs its element alignment within the received buffer
    const offset = data.byteOffset % bytes === 0 ? data : data.slice();
    const view = bytes === 1 ? offset : bytes === 2 ? new Uint16Array(offset.buffer, offset.byteOffset, offset.byteLength / 2)
      : new Float32Array(offset.buffer, offset.byteOffset, offset.byteLength / 4);
    gl.texImage2D(gl.TEXTURE_2D, 0, internal, width, height, 0, format, type, view);
  }
  const ws = new WebSocket(opts.ws, ['foxglove.sdk.v1', 'foxglove.websocket.v1']);
  ws.binaryType = 'arraybuffer';
  B.opened = performance.timeOrigin + performance.now();
  const subs = {};
  let nextSub = 1;
  ws.onerror = () => B.errors.push('websocket error');
  ws.onmessage = (event) => {
    if (typeof event.data === 'string') {
      const m = JSON.parse(event.data);
      if (m.op === 'advertise') {
        const asked = [];
        for (const ch of m.channels) {
          B.channels[ch.topic] = ch.schemaName;
          const name = byTopic[ch.topic];
          if (name && !Object.values(subs).some((v) => v.name === name)) {
            const id = nextSub++;
            subs[id] = { name, schema: ch.schemaName };
            asked.push({ id, channelId: ch.id });
          }
        }
        if (asked.length) ws.send(JSON.stringify({ op: 'subscribe', subscriptions: asked }));
      }
      return;
    }
    const bytes = new Uint8Array(event.data);
    if (bytes[0] !== 1) return;
    const view = new DataView(event.data);
    const sub = subs[view.getUint32(1, true)];
    if (!sub) return;
    const s = B.streams[sub.name], payload = bytes.subarray(13), now = performance.timeOrigin + performance.now();
    s.received.push(now);
    let job;
    if (sub.schema === 'foxglove.RawImage') { const f = fields(payload); job = { kind: 'raw', f, stamp: stampMs(f) }; }
    else if (sub.schema === 'foxglove.CompressedImage') { const f = fields(payload); job = { kind: 'jpeg', f, stamp: stampMs(f) }; }
    else {
      const text = decoder.decode(payload);
      let stamp = null;
      try {
        let v = JSON.parse(text);
        for (const key of (opts.stamp_field || 'header.stamp').split('.')) v = v == null ? v : v[key];
        // WHY the offset: a board's ServoState is stamped on CLOCK_MONOTONIC (seconds since boot); the caller passes
        // epoch - monotonic (host clock), the same move RobotDx's watch makes before it paints
        if (typeof v === 'number' && v > 0) stamp = v < 1e9 ? v * 1000 + (opts.monotonic_offset_ms || NaN) : v * 1000;
      } catch (e) { /* not JSON: no stamp */ }
      job = { kind: 'text', text, stamp };
    }
    const idle = !s.pending && !s.busy;
    s.pending = job;  // newest wins: a picture behind is a picture to skip (Foxglove's Image panel does the same)
    if (idle) paint(sub.name, s);
  };
}

(async () => {
  const opts = JSON.parse(process.argv[2]);
  const seconds = opts.seconds || 10;
  const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', headless: true,
    args: ['--no-first-run', '--disable-extensions', '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
      '--disable-backgrounding-occluded-windows'] });
  const out = { ws: opts.ws, topics: opts.topics, seconds, streams: {} };
  try {
    // `video`: also record the page (the report's hero clip): a .webm of exactly what was painted
    const context = await browser.newContext({ viewport: { width: 1400, height: 900 },
      ...(opts.video ? { recordVideo: { dir: require('path').dirname(opts.video), size: { width: 1400, height: 900 } } } : {}) });
    const page = await context.newPage();
    out.page_errors = [];
    page.on('pageerror', (error) => out.page_errors.length < 5 && out.page_errors.push(String(error)));
    // WHY a loopback page, not about:blank: Chrome's Local Network Access checks refuse a ws://127.0.0.1 from an opaque
    // origin (net::ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS); a viewer served from this host (RobotDx, Foxglove
    // desktop) is a loopback page too
    const http = require('http');
    const server = http.createServer((req, res) => { res.writeHead(200, { 'content-type': 'text/html' }); res.end('<!doctype html><title>fx</title><body></body>'); });
    await new Promise((r) => server.listen(0, '127.0.0.1', r));
    out.page = `http://127.0.0.1:${server.address().port}/`;
    await page.goto(out.page);
    server.close();
    await page.evaluate(client, opts);
    if (opts.list) {  // just the advertised channels: {topic: schema}
      await new Promise((r) => setTimeout(r, 2000));
      out.channels = await page.evaluate(() => window.__fx.channels);
      await browser.close();
      console.log(JSON.stringify(out));
      return;
    }
    const firstBy = Date.now() + (opts.timeoutS || 15) * 1000;
    // the window starts at the first paint of every stream (or the timeout), as the RobotDx ruler's does
    while (Date.now() < firstBy) {
      const ready = await page.evaluate(() => Object.values(window.__fx.streams).every((s) => s.first !== null));
      if (ready) break;
      await new Promise((r) => setTimeout(r, 50));
    }
    const start = await page.evaluate(() => performance.timeOrigin + performance.now());
    await new Promise((r) => setTimeout(r, seconds * 1000));
    const got = await page.evaluate((start) => {
      const B = window.__fx, out = {};
      for (const [name, s] of Object.entries(B.streams)) {
        const painted = s.painted.filter((t) => t >= start), received = s.received.filter((t) => t >= start);
        const span = (performance.timeOrigin + performance.now() - start) / 1000;
        out[name] = { first_paint_ms: s.first === null ? null : Math.round(s.first), painted_fps: +(painted.length / span).toFixed(1),
          received_per_s: +(received.length / span).toFixed(1), size: s.size,
          samples: s.latency.slice(s.latency.length - painted.length).map((v) => +v.toFixed(1)) };
      }
      return { streams: out, channels: B.channels, errors: B.errors };
    }, start);
    Object.assign(out, got);
    if (opts.video) {
      await context.close();
      await page.video().saveAs(opts.video);
      out.video = opts.video;
    }
  } catch (error) {
    out.error = String(error && error.message || error);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
