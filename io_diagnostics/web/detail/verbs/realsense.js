// The RealSense verb table for IOConsole (web/detail/console.js): driver_realsense's own Python calls (cam is the open camera, f the
// frame on screen), so a line pastes into a script. The parser that decides is the host's (io_diagnostics/consoles/rs_probe.py).
'use strict';
(function (root) {
  const SNIPPETS = ['cam.start()', 'cam.stop()', 'cam.hardware_reset()', 'f = cam.capture()', 'f = None', 'cam.conf_get("', 'cam.conf_set("',
    'cam.conf_options()', 'cam.read_back()', 'f.point(', 'f.roi(', 'f.depth_m['];
  const realsense = {
    subtitle: "driver_realsense's Python: cam = the open camera, f = the frame on screen",
    placeholder: 'cam.conf_set("depth.laser_power", 210)    (Tab completes, ↑↓ history, help)',
    // WHY one "word": a Python call has no spaces to split on, so completion is over whole snippets and option names
    complete(head, ctx) {
      if (head) return [];
      return null;
    },
    tree: { '': [...SNIPPETS, 'help', 'clear'] },
    hint(text, ctx, esc) {
      const options = ctx.options || {};
      let m;
      if (!text.trim()) return 'cam.start() · f = cam.capture() · f.point(u, v) · f.roi(u0, v0, u1, v1) · cam.conf_get("…") · cam.conf_set("…", v) · cam.read_back() · help';
      if ((m = text.match(/^cam\.conf_[gs]et\(\s*["']([^"',]*)$/))) {
        const list = Object.keys(options).filter((o) => o.startsWith(m[1]) || o.split('.')[1].startsWith(m[1]));
        return list.length ? `${list.length} options: ${list.slice(0, 14).map(esc).join('  ')}${list.length > 14 ? ' …' : ''}` : 'no such option on this camera';
      }
      if ((m = text.match(/^cam\.conf_set\(\s*["']([^"']+)["']\s*,/))) {
        const o = options[m[1]];
        return o ? `<b>${esc(m[1])}</b>  [${o.min} … ${o.max}] step ${o.step} · default ${o.default}${o.ro ? ' · read-only' : ''}\n<span class="conv">out of range is refused (as librealsense does); a value between steps snaps to the step</span>` : `${esc(m[1])}: not an option of this camera`;
      }
      if (/^f\.point\(/.test(text)) return 'f.point(<b>u</b>, <b>v</b>)  a pixel of the colour stream (640×480: the centre is 320, 240) → the 3D point in mm';
      if (/^f\.roi\(/.test(text)) return 'f.roi(<b>u0, v0, u1, v1</b>)  a box on the colour stream → depth fill, mean, σ, min, max in mm';
      if (/^f\.depth_m\[/.test(text)) return 'f.depth_m[<b>v</b>, <b>u</b>]  numpy order: row, then column → metres';
      return null;
    },
    help() {
      return ['cam.start() · cam.stop() · cam.hardware_reset()   stream on / off; power-cycle (options back to defaults)',
        'f = cam.capture()   freeze: f is this capture · f = None   follow the stream again (nothing sent)',
        'cam.conf_get("depth.laser_power") · cam.conf_set("depth.laser_power", 210) · cam.conf_options() · cam.read_back()',
        'f.point(u, v) → 3D point in mm · f.roi(u0, v0, u1, v1) → depth stats · f.depth_m[v, u] → metres   (u, v on the colour stream)',
        'f.point / f.roi are this console\'s helpers (proposed for RgbdFrame); every other line is the driver\'s API as is.',
        'The GUI types these same lines (tagged GUI): click the frame = f.point, drag = f.roi, the knobs = cam.conf_set. STOP (Esc) stops the stream.'];
    },
  };
  root.IOConsoleVerbs = root.IOConsoleVerbs || {};
  root.IOConsoleVerbs.realsense = realsense;
})(typeof window !== 'undefined' ? window : globalThis);
