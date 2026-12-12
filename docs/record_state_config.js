#!/usr/bin/env node
// Record the State / Configuration proposals (2026-12-11): every walkthrough step of every variant, light and
// dark, at 1280x800, through headless Chrome over CDP. Also measures, per shot: console errors / exceptions,
// horizontal page overflow (scrollWidth > clientWidth) and DOM row count. Writes PNGs + measure.json into
// reports/media/state-config-2026-12-11/. Standalone HTML only: opens no device.
// Run: node ~/io-monitor/docs/record_state_config.js
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const REPO = path.resolve(__dirname, '..');
const DIR = path.join(REPO, 'prototypes', 'state-config-2026-12-11');
const OUT = '/home/bam/io-monitor/reports/media/state-config-2026-12-11';
const VARIANTS = ['v1-tview', 'v2-unfold', 'v3-columns', 'v4-changes-first', 'v5-inspector'];
const PORT = 9400 + Math.floor(Math.random() * 400);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const prof = fs.mkdtempSync('/tmp/claude-1000/sc-chrome-');
  const chrome = spawn('/usr/bin/google-chrome', ['--headless=new', '--disable-gpu', `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${prof}`, '--window-size=1280,800', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' });
  try {
    let targets;
    for (let i = 0; i < 50; i++) { try { targets = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json(); break; } catch { await sleep(200); } }
    const page = targets.find((t) => t.type === 'page');
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((r) => ws.addEventListener('open', r));
    let id = 0; const pending = new Map(); let errors = [];
    ws.addEventListener('message', (m) => {
      const d = JSON.parse(m.data);
      if (d.id && pending.has(d.id)) { pending.get(d.id)(d.result || d); pending.delete(d.id); }
      if (d.method === 'Runtime.exceptionThrown') errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
      if (d.method === 'Runtime.consoleAPICalled' && d.params.type === 'error') errors.push(d.params.args.map((a) => a.value || a.description).join(' '));
    });
    const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
    await send('Runtime.enable'); await send('Page.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    const measure = {};
    for (const v of VARIANTS) {
      for (const mode of ['light', 'dark']) {
        for (let step = 0; step < 8; step++) {
          errors = [];
          await send('Page.navigate', { url: `file://${DIR}/${v}.html?step=${step}&mode=${mode}` });
          await sleep(1800);
          const r = await send('Runtime.evaluate', { returnByValue: true, expression: `(() => {
            const chips = document.querySelectorAll('.sc-walk .chip');
            const on = [...chips].findIndex(c => c.classList.contains('on'));
            const d = document.documentElement;
            return { steps: chips.length, on, label: chips[on] && chips[on].textContent,
              overflowX: Math.max(d.scrollWidth, document.body.scrollWidth) - d.clientWidth,
              nodes: document.querySelectorAll('*').length };
          })()` });
          const info = r.result.value;
          if (step >= info.steps) break;
          const shot = await send('Page.captureScreenshot', { format: 'png' });
          const name = `${v.split('-')[0]}-step${step + 1}-${mode}.png`;
          fs.writeFileSync(path.join(OUT, name), Buffer.from(shot.data, 'base64'));
          measure[name] = { ...info, errors: [...errors] };
          console.log(name, JSON.stringify(measure[name]));
        }
      }
    }
    fs.writeFileSync(path.join(OUT, 'measure.json'), JSON.stringify(measure, null, 1));
    ws.close();
  } finally { chrome.kill('SIGTERM'); }
}
main().catch((e) => { console.error(e); process.exit(1); });
