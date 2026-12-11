"""Build reports/media/rs-config-2026-12-10.html: the RealSense Configuration tab on the pilot cell's two D435s (lane rs-config).

    /usr/bin/python3 docs/build_rs_config_report.py [SHOTS_DIR] [OUT_HTML]

SHOTS_DIR is what docs/record_rs_config.js wrote (its PNGs and measured.json). Every picture is cropped to the page's content pane
and inlined as a JPEG, so the page is one file (it goes under the gitignored reports/media/: inlined captures). Needs Pillow.
"""

from __future__ import annotations

import base64
import html
import io
import json
import sys
from pathlib import Path

from PIL import Image

MAIN = Path("/home/bam/io-diagnostics")
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else MAIN / "reports" / "media" / "rs-config-2026-12-10"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else MAIN / "reports" / "media" / "rs-config-2026-12-10.html"
CROP = (325, 30, 1500, 830)  # the entity page's pane, without the tree and the status bar

STEPS = [
    ("overhead-config-before", "1 · Overhead D435 042222070792, Configuration, before",
     "16 settings from the driver's config records (filtered to colour here): values read idle, no stream. gain 64."),
    ("side-config-before", "1 · Side D435 044322072026, Configuration, before", "The same 16 settings, its own serial in the header."),
    ("overhead-edit-confirm", "2 · Edit… asks once, naming the camera",
     "New for a board that stores nothing: it says the change is live, there is no Save, and a power cycle (or Reset all to defaults) puts the defaults back."),
    ("overhead-config-after-edit", "2 · gain 64 → 40 on the overhead: accepted, read back",
     "set_config ran with --device usb:6-1 and the overhead's RealSense serial as the confirm; the value shown is the driver's read-back."),
    ("side-config-after-edit", "3 · The side camera did not move", "gain still 64 on 044322072026."),
    ("overhead-out-of-range", "4 · laser_power 400 mW: refused by the driver",
     "ConfigRejected from driver_realsense, shown on the row: 400 is outside [0, 360]. The camera kept 150 (the box still shows what was typed)."),
    ("overhead-reset-one-menu", "5 · Reset one setting to its default", "↺ on gain: the factory default, 64."),
    ("overhead-before-reset-all", "5 · Reset all to defaults (new)", "The bar counts the settings not at their default and offers the one-press reset."),
    ("overhead-after-reset-all", "5 · After Reset all", "laser_power back to 150; the bar no longer offers a reset."),
    ("overhead-command-started", "6 · A second window streams the overhead (Command tab, Started)",
     "The SHIPPED console (backend real) on the fake SDK: colour 640×480 @30, depth aligned; its process now holds video0/1."),
    ("overhead-refused-while-streaming", "6 · …and a write to the overhead is refused",
     "The driver's own camera_free precondition (exit 3, ActionRefused), now shown in words instead of 'the plugin exited 3'. Stop frees it."),
]


def jpeg(name: str) -> str:
    image = Image.open(SHOTS / f"{name}.png").convert("RGB").crop(CROP)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=78, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def measured_table(rows: list[dict]) -> str:
    body = "".join(
        f"<tr><td>{'PASS' if row.get('ok') else 'FAIL'}</td><td>{html.escape(row['label'])}</td>"
        f"<td class=m>{row.get('x', '')},{row.get('y', '')} · {row.get('w', '')}×{row.get('h', '')}</td>"
        f"<td class=m>{'in view' if row.get('inView') else 'OUT'} · {'uncovered' if row.get('notCovered') else 'COVERED'}</td>"
        f"<td>{html.escape(str(row.get('text', '')))[:110]}</td></tr>" for row in rows)
    return f"<table><tr><th></th><th>element</th><th>box (px)</th><th>seen</th><th>text</th></tr>{body}</table>"


def main() -> None:
    data = json.loads((SHOTS / "measured.json").read_text())
    measured, facts = data["measured"], data["facts"]
    total = sum(len(rows) for rows in measured.values())
    passed = sum(1 for rows in measured.values() for row in rows if row.get("ok"))
    figures = "".join(
        f"<section><h3>{html.escape(title)}</h3><p>{html.escape(caption)}</p><img src=\"{jpeg(name)}\" alt=\"{html.escape(title)}\">"
        f"{measured_table(measured.get(name, []))}</section>" for name, title, caption in STEPS)
    page = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>RealSense Configuration, two D435s</title>
<style>
:root {{ --bg:#fff; --fg:#1d1d1f; --muted:#666; --line:#e3e3e3; --ok:#1a7f37; --code:#f5f5f7; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#161618; --fg:#eee; --muted:#aaa; --line:#333; --ok:#4ac26b; --code:#222; }} }}
body {{ background:var(--bg); color:var(--fg); font:15px/1.5 system-ui,sans-serif; max-width:1180px; margin:0 auto; padding:24px 16px 60px; }}
h1 {{ font-size:24px; margin:0 0 6px; }} h2 {{ margin-top:36px; }} h3 {{ margin:28px 0 4px; font-size:16px; }}
p, li {{ max-width:880px; }} .muted {{ color:var(--muted); }}
img {{ width:100%; border:1px solid var(--line); border-radius:6px; }}
table {{ border-collapse:collapse; font-size:12.5px; margin:6px 0 0; width:100%; }} td, th {{ border-bottom:1px solid var(--line); padding:3px 8px; text-align:left; vertical-align:top; }}
td:first-child {{ color:var(--ok); font-weight:600; }} .m, code {{ font-family:ui-monospace,monospace; }} code {{ background:var(--code); padding:0 4px; border-radius:3px; }}
.verdict {{ font-size:17px; font-weight:600; }}
</style></head><body>
<h1>RealSense Configuration on the pilot cell's two D435s</h1>
<p class=muted>Lane rs-config · 2026-12-10 · io-diagnostics branch <code>lane/rs-config</code> · HARDWARE OFF: driver_realsense's own fake SDK, through the SHIPPED plugin and console</p>
<p class=verdict>The shipped <code>plugins.d/intel_rgbd.toml</code> + driver_realsense d4d98f4 now edit each camera's settings end to end in RobotDx; four host gaps found and fixed on the way. Plugging in the real D435s is the only untested step.</p>
<ul>
<li><b>Both rows</b> show 16 settings from the driver's <code>config</code> records: values, ranges, defaults, writable, read idle (no stream).</li>
<li><b>Edit gain on the overhead only</b>: set_config reached serial 042222070792 (confirm token = its RealSense serial), the row reads 40 back, the side camera stays 64.</li>
<li><b>Out of range</b> (laser 400 mW): the driver's ConfigRejected on the row, nothing written. <b>Reset</b> one key, then all, returns the defaults.</li>
<li><b>camera_free</b>: while the Command tab streams the overhead in another window, a write is refused with the driver's reason (and, by the driver's own rule, so is a write to the side camera); Stop frees it.</li>
<li>Measured: <b>{passed} of {total}</b> key elements visible, non-zero, in the viewport and not covered (getBoundingClientRect + elementFromPoint), lane server :8844.</li>
</ul>
<h2>What was broken, and the fix</h2>
<ol>
<li><b>Every write read back on the wrong row.</b> The driver names its camera <code>host/usb-6-1/d435-F1A00001</code>; the host re-roots that onto the row by the entity carrying the row's hardware_id. An <code>act</code>'s read-back prints config records only (no entity), so it landed on a stray key and every set said "the board kept 64 (asked 40)". <code>runner.reroot</code> now remembers each hardware_id's alias (also fixes follow / watch lines, which carry no entity either).</li>
<li><b>No "reset all" for a board that stores nothing.</b> "Revert all" needs stored values; a RealSense has none. New: <code>reset(to="default")</code> with no key (only for such a board; moteus keeps its rule) and a <b>Reset all to defaults</b> button; the Edit… confirm says there is no Save.</li>
<li><b>A refusal said "the plugin exited 3".</b> The driver's ActionRefused message (camera held, by whom) is now the row's message.</li>
<li><b>The test tripwire no longer guarded the moved driver.</b> <code>driver_realsense.diagnostics</code> added; only the fake world passes.</li>
</ol>
<h2>Driver gaps (not fixed here: driver_realsense untouched)</h2>
<ol>
<li><b>Two cameras' diagnoses refuse each other.</b> <code>driver_realsense/src/driver_realsense/diagnostics.py</code> <code>rack_bus_lock</code> takes <code>LOCK_EX | LOCK_NB</code>; <code>plugins.d/intel_rgbd.toml</code> (2026-10-29) relies on diagnose taking it SHARED. On the fake cell about 1 first poll in 3 showed one camera as "the rack bus lock is held by another process (an experiment runs)". Pinned: <code>test_a_diagnose_reads_the_sdk_while_the_other_camera_s_diagnose_holds_the_lock_shared</code> (xfail strict; it turns red the day the driver is fixed, so remove the mark then).</li>
<li><b>One streaming camera blocks writes to every camera.</b> <code>passive_preconditions</code> / the act's camera_free check scans every RealSense's holders, not the target's ("No other process holds a RealSense"). With the overhead streaming during an arm session, the side camera cannot be configured. Pinned as it is; whether it should be per camera is the driver owner's call.</li>
</ol>
<h2>How it runs on fakes</h2>
<p><code>tests/fixtures/realsense-fake-sdk/</code>: a <code>sitecustomize.py</code> active only with <code>IO_DIAGNOSTICS_FAKE_REALSENSE</code> set and itself on <code>PYTHONPATH</code>. In the plugin process it runs the same <code>diagnostics.main</code> with an Environment over driver_realsense's own <code>_fake_rs</code> + <code>FakeHost</code>; in the console it patches the SDK and sysfs and the console runs as shipped. Option values live in one file so every process sees the others' writes; a started stream holds its camera in the fake /proc. No driver edit. The only change to the declaration: its rack-queue <code>pause_*</code> lines are dropped (a real arm job must not pause a fake camera).</p>
<p class=muted>Facts read from the page: {html.escape(json.dumps({k: v for k, v in facts.items() if k != "modal"}, ensure_ascii=False))}</p>
<h2>Screenshots, measured</h2>
{figures}
</body></html>"""
    OUT.write_text(page)
    print(f"{OUT} · {OUT.stat().st_size / 1e6:.2f} MB · {passed}/{total} measured PASS")


if __name__ == "__main__":
    main()
