// The OBSBOT verb table for IOConsole (web/detail/console.js): the obsbot-agent / obsbot-net verbs agents already type, in degrees
// (+pan right, +tilt up, zoom 0 wide .. 100 tight). The parser that decides is the host's (io_diagnostics/consoles/obsbot_agent.py);
// this table only completes and explains.
'use strict';
(function (root) {
  const USAGE = {
    status: 'status   pose, ranges, move counter; sends nothing',
    snapshot: 'snapshot   a fresh picture (shown under the live one)',
    goto: 'goto [--pan DEG] [--tilt DEG] [--zoom 0-100]   absolute aim; an axis left out holds',
    look: 'look left|right|up|down [--degrees N]   relative turn, default 20°',
    zoom: 'zoom in|out|N   in/out = ±20; N absolute 0..100',
    center: 'center   home: pan 0, tilt 0, widest zoom',
    'center-on': 'center-on --x X --y Y   that pixel of the 1920×1080 picture to the middle (click the picture)',
    scan: 'scan [--steps 5] [--span 120] [--tilt T]   a pan sweep, one picture per step, then home',
  };
  const obsbot = {
    subtitle: "obsbot-agent's verbs: degrees, +pan right, +tilt up, zoom 0–100",
    placeholder: 'goto --pan 10 --tilt -28 --zoom 40    (Tab completes, ↑↓ history, help)',
    tree: { '': [...Object.keys(USAGE), 'help', 'clear'], goto: ['--pan', '--tilt', '--zoom'], look: ['left', 'right', 'up', 'down'],
      zoom: ['in', 'out'], 'center-on': ['--x', '--y'], scan: ['--steps', '--span', '--tilt'] },
    complete(head) {
      const words = head.split(' ');
      const verb = words[0] === 'obsbot-agent' || words[0] === 'obsbot-net' ? words[1] : words[0];
      if (verb === 'look' && words.length >= 2) return ['--degrees'];
      if (verb === 'goto' && words.length >= 2) return ['--pan', '--tilt', '--zoom'].filter((o) => !words.includes(o));
      if (verb === 'center-on' && words.length >= 2) return ['--x', '--y'].filter((o) => !words.includes(o));
      return null;
    },
    hint(text, ctx, esc) {
      const t = text.trim().split(/\s+/).filter((w) => w !== 'obsbot-agent' && w !== 'obsbot-net');
      if (!text.trim()) return 'goto --pan DEG --tilt DEG --zoom N   look left|right|up|down   zoom in|out|N   center   center-on --x X --y Y   snapshot   scan   help';
      const u = USAGE[t[0]];
      if (!u) return null;
      const r = ctx.ranges || {};
      let conv = '';
      if (t[0] === 'goto' || t[0] === 'look') conv = `pan ${(r.pan_deg || [-130, 130]).join('…')}°, tilt ${(r.tilt_deg || [-90, 90]).join('…')}°: past a stop the camera holds at it (clamped, not refused)`;
      if (t[0] === 'zoom') conv = 'zoom 0 = 78° wide, 100 = 23° (the measured lens)';
      return `<b>${esc(u)}</b>${conv ? `\n<span class="conv">${esc(conv)}</span>` : ''}`;
    },
    help() {
      return [...Object.values(USAGE), 'A leading obsbot-agent / obsbot-net is fine: a line from a shell pastes as is.',
        'The GUI types these same lines (tagged GUI): click the picture = center-on, scroll = zoom, the pad = look, a saved view = goto.',
        'STOP (or Esc) holds the gimbal where it is and ends a scan.'];
    },
  };
  root.IOConsoleVerbs = root.IOConsoleVerbs || {};
  root.IOConsoleVerbs.obsbot = obsbot;
})(typeof window !== 'undefined' ? window : globalThis);
