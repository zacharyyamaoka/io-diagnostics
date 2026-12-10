// The moteus verb table for IOConsole (web/detail/console.js): what can be typed at a moteus board, in tview's own syntax, plus this
// console's `gen` (a signal the console process streams). The parser that decides is the host's (io_diagnostics/consoles/tview.py);
// this table only completes and explains. A new device brings its own file here (verbs/<device>.js), never code in console.js.
'use strict';
(function (root) {
  const DPOS_OPTS = 'p<kp scale> d<kd scale> i<ilimit scale> f<feedforward N·m> t<timeout s> v<velocity limit> a<accel limit> b1(ignore position bounds)';
  const WAVES = ['step', 'square', 'sine', 'chirp'];
  const fmt = (x, d = 4) => (x === null || x === undefined || Number.isNaN(x) ? 'nan' : String(+Number(x).toFixed(d)));
  const num = (t) => { const v = parseFloat(t); return Number.isFinite(v) ? v : NaN; };

  const moteus = {
    subtitle: 'tview syntax: output revolutions, rev/s and N·m, as the board takes them',
    placeholder: 'd pos 0.25 0 2    (Tab completes, ↑↓ history, help)',
    tree: { '': ['d', 'conf', 'tel', 'gen', 'help', 'clear'], d: ['pos', 'stop'], conf: ['get', 'set', 'enumerate'], tel: ['get', 'list'],
      'tel get': ['servo_stats', 'servo_cmd'], gen: [...WAVES, 'stop'] },
    // ctx.keys: the board's conf keys (the console process lists them at open)
    complete(head, ctx) { return head === 'conf get' || head === 'conf set' ? ctx.keys || [] : null; },
    hint(text, ctx, esc) {
      const t = text.trim().split(/\s+/);
      const conf = ctx.conf || {};
      if (!text.trim()) return 'd pos &lt;position rev&gt; &lt;velocity rev/s&gt; &lt;max_torque N·m&gt; [options]   d stop   gen sine &lt;amp rev&gt; &lt;Hz&gt; &lt;max_torque&gt;   conf get|set &lt;key&gt;   tel get servo_stats   help';
      if (t[0] === 'd' && t[1] === 'pos') {
        const args = t.slice(2), idx = text.endsWith(' ') ? args.length : Math.max(0, args.length - 1);
        const names = ['position rev', 'velocity rev/s', 'max_torque N·m'];
        let h = `d pos ${names.map((n, i) => (i === idx ? `<b>&lt;${n}&gt;</b>` : `&lt;${n}&gt;`)).join(' ')} ${idx >= 3 ? `<b>[${esc(DPOS_OPTS)}]</b>` : `[${esc(DPOS_OPTS)}]`}`;
        const conv = [];
        const hiRev = conf['servopos.position_max'];
        if (args[0] !== undefined) conv.push(args[0] === 'nan' ? 'position nan = hold / track the velocity' : `position ${esc(args[0])} rev = ${fmt(num(args[0]) * 360, 1)}°${Number.isFinite(hiRev) && Math.abs(num(args[0])) > Math.abs(hiRev) ? ` (outside servopos ±${fmt(hiRev, 3)} rev: the board saturates there)` : ''}`);
        if (args[1] !== undefined) conv.push(`velocity = ${fmt(num(args[1]) * 360, 1)} °/s`);
        if (args[2] !== undefined && ctx.maxTorque) conv.push(`max torque ${esc(args[2])} N·m${num(args[2]) > ctx.maxTorque ? ` (the current limit caps it at ${fmt(ctx.maxTorque, 2)})` : ''}`);
        if (args.length >= 3 && !args.slice(3).some((o) => o[0] === 't')) conv.push(`watchdog: stops obeying after ${fmt(conf['servo.default_timeout_s'], 3)} s unless resent; add tnan to hold`);
        if (conv.length) h += `\n<span class="conv">${conv.join(' · ')}</span>`;
        return h;
      }
      if (t[0] === 'gen' && t[1] && t[1] !== 'stop') {
        const args = t.slice(2), idx = text.endsWith(' ') ? args.length : Math.max(0, args.length - 1);
        const names = ['amplitude rev', 'frequency Hz', 'max_torque N·m'];
        let h = `gen ${esc(t[1])} ${names.map((n, i) => (i === idx ? `<b>&lt;${n}&gt;</b>` : `&lt;${n}&gt;`)).join(' ')} [c&lt;centre rev&gt;]`;
        h += '\n<span class="conv">this console\'s own verb: the console process streams it as d pos at 50 Hz (centre = where the joint is); gen stop ends it'
          + `${args[0] !== undefined ? ` · amplitude ${fmt(num(args[0]) * 360, 1)}°` : ''}</span>`;
        return h;
      }
      return null; // the console's completion list
    },
    help() {
      return ['d pos <pos> <vel> <max_torque> [options]   position mode; pos nan = velocity; p0 d0 i0 f<N·m> = torque',
        `   options: ${DPOS_OPTS}`,
        "d stop   (d brake / d rezero are not in driver_moteus' API yet)",
        'gen step|square|sine|chirp <amplitude rev> <frequency Hz> <max_torque> [c<centre rev>] · gen stop   (this console\'s: streamed as d pos at 50 Hz)',
        "conf get <key> · conf set <key> <value> (RAM; Save is the Configuration tab's) · conf enumerate",
        'tel get servo_stats · tel get servo_cmd · tel list',
        "Units are the board's: output revolutions (1 rev = 360°), rev/s, N·m. Esc = d stop anywhere on this tab.",
        "A typed d line takes over from the GUI's stream: sent once, so the board's watchdog ends it unless it says tnan."];
    },
  };
  root.IOConsoleVerbs = root.IOConsoleVerbs || {};
  root.IOConsoleVerbs.moteus = moteus;
})(typeof window !== 'undefined' ? window : globalThis);
