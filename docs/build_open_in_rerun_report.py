"""Builds reports/open-in-rerun-2026-12-11.html (the main checkout's reports/, media beside it in reports/media/open-in-rerun-2026-12-11/).

    python3 /home/bam/bam_ws/src/core/io-monitor/docs/build_open_in_rerun_report.py

The media are real captures (docs/capture_open_in_rerun.js on a real RobotDx host, docs/rerun_still.py on the native viewer,
headless); this file only lays them out. Text-only page: it references the media, so it stays small and is committed.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

MAIN = Path("/home/bam/bam_ws/src/core/io-monitor")
OUT = MAIN / "reports" / "open-in-rerun-2026-12-11.html"
MEDIA = "media/open-in-rerun-2026-12-11"
IO_SHA, LK_SHA = "8c1bce4", "c7e0b2c"

DEVICES = [
    ("usb-6-2", "RealSense D405 (RGBD camera)", "Colour and depth side by side, live at 10 pictures a second. The plug-in RealSense was idle "
     "(<code>color_enabled</code> False), so the view asked it to stream with one <code>set_config</code> and put it back to "
     "idle when the view closed (log: <code>put the camera back</code>). No point cloud here: this deployment started on an older "
     "robot_msgs, so its <code>CameraInfo.k</code> arrives flat (9,) and the viewer's robot_msgs refuses it. The 3D panel is wired "
     "and appears once the deployment is restarted."),
    ("usb-1-3", "fdcanusb 272813EF + 6 moteus boards (CAN bus)", "One plot per field of the state: position (deg), velocity "
     "(deg/s), effort, temperature, voltage and fault, one line per board, plus the adapter's bitrates. Read-only: the view only "
     "subscribes, so no board is ever commanded. A board's own row (<code>.../can11</code>) opens the same bus focused on that "
     "board alone (tested on the real bus: only can15's lines, every field over 100 rows)."),
    ("usb-1-2", "OBSBOT Tiny 4K (PTZ webcam)", "Its picture. This part cannot switch a stream on, so the view asks it for the "
     "camera contract's query-only <code>identify</code> snapshot, one after another (about 2 a second)."),
    ("usb-5-1", "EMEET PIXY (UVC webcam)", "Its picture, from back-to-back snapshots as above (about 5 to 10 a second)."),
]


def figure(src: str, caption: str, width: str = "100%") -> str:
    return (f'<figure><a href="{src}"><img src="{src}" alt="{html.escape(caption)}" style="width:{width}" loading="lazy"></a>'
            f"<figcaption>{caption}</figcaption></figure>")


SEAM = """<svg viewBox="0 0 980 230" role="img" aria-label="Open in Rerun: the press, the deployment, the view process, the viewer">
<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--ink2)"/></marker></defs>
<g font-size="13" fill="var(--ink)">
<rect x="10" y="20" width="170" height="70" rx="8" class="b"/><text x="95" y="48" text-anchor="middle">RobotDx page</text><text x="95" y="68" text-anchor="middle" class="m">[Open in Rerun]</text>
<rect x="230" y="20" width="200" height="70" rx="8" class="b new"/><text x="330" y="44" text-anchor="middle">host: rerun_open.py</text><text x="330" y="62" text-anchor="middle" class="m">POST /deployments/rerun</text><text x="330" y="78" text-anchor="middle" class="m">row → device key, focus</text>
<rect x="480" y="20" width="210" height="70" rx="8" class="b"/><text x="585" y="44" text-anchor="middle">launcher.ensure</text><text x="585" y="62" text-anchor="middle" class="m">lk start &lt;device&gt;</text><text x="585" y="78" text-anchor="middle" class="m">(existing, PEP 0019)</text>
<rect x="740" y="20" width="230" height="70" rx="8" class="b"/><text x="855" y="44" text-anchor="middle">device deployment</text><text x="855" y="62" text-anchor="middle" class="m">like_keras attach socket</text><text x="855" y="78" text-anchor="middle" class="m">current_state, depth, …</text>
<rect x="400" y="140" width="330" height="76" rx="8" class="b new"/><text x="565" y="162" text-anchor="middle">view process: rerun_device_view.py</text><text x="565" y="180" text-anchor="middle" class="m">lk.attach → DataRecorder(Rerun(layout="device"))</text><text x="565" y="198" text-anchor="middle" class="m">idle camera: set_config stream-on / identify</text>
<rect x="40" y="140" width="290" height="76" rx="8" class="b"/><text x="185" y="166" text-anchor="middle">stock Rerun viewer</text><text x="185" y="186" text-anchor="middle" class="m">rerun --connect &lt;gRPC&gt; (native)</text><text x="185" y="204" text-anchor="middle" class="m">web viewer: fallback</text>
</g>
<g stroke="var(--ink2)" stroke-width="1.6" fill="none" marker-end="url(#a)">
<path d="M180,55H226"/><path d="M430,55H476"/><path d="M690,55H736"/><path d="M855,90V178H734"/><path d="M400,178H334"/><path d="M330,90V136"/>
</g>
<g font-size="11" fill="var(--ink2)"><text x="862" y="125">ports (read)</text><text x="340" y="170">gRPC</text><text x="336" y="118">start / reuse</text></g>
</svg>"""


def main() -> None:
    captures = json.loads((MAIN / "reports" / MEDIA / "captures.json").read_text())
    by_slug = {row["slug"]: row for row in captures}
    cards = []
    for slug, title, words in DEVICES:
        answer = (by_slug.get(slug) or {}).get("answer") or {}
        cards.append(f"""<section class="dev"><h3>{html.escape(title)}</h3><p>{words}</p>
<div class="two">{figure(f"{MEDIA}/{slug}-native.jpg", "The native Rerun viewer on this device's view (Rerun's own headless viewer, <code>rerun --connect</code>, screenshot through its control API)")}
{figure(f"{MEDIA}/{slug}-clicked.jpg", f"The page after the click: <code>{html.escape(str(answer.get('state', '')))}</code>, device <code>{html.escape(str(answer.get('device', '')))}</code>")}</div></section>""")
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Open in Rerun</title>
<style>
:root{{--bg:#fbfbfa;--card:#fff;--ink:#1d1f23;--ink2:#5b616b;--line:#e3e3df;--ok:#1d7a46;--warn:#9a6200;--new:#2457c5}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#141518;--card:#1c1e22;--ink:#e8e8e6;--ink2:#a1a6ae;--line:#2e3137;--ok:#5cc98b;--warn:#e0a84a;--new:#7aa2ff}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:24px 16px 80px}} h1{{font-size:26px;margin:0 0 6px}} h2{{margin-top:40px;font-size:19px;border-bottom:1px solid var(--line);padding-bottom:6px}}
h3{{margin:0 0 6px;font-size:16px}} code{{font-size:13px;background:color-mix(in srgb,var(--ink) 7%,transparent);padding:1px 4px;border-radius:4px}}
.verdict{{font-size:17px;padding:14px 16px;border-left:4px solid var(--ok);background:var(--card);border-radius:6px}}
.dev,.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:14px 0}}
.two{{display:grid;grid-template-columns:3fr 2fr;gap:14px}} @media (max-width:800px){{.two{{grid-template-columns:1fr}}}}
figure{{margin:0}} img,video{{max-width:100%;border:1px solid var(--line);border-radius:6px;display:block}} figcaption{{color:var(--ink2);font-size:13px;margin-top:4px}}
table{{border-collapse:collapse;width:100%;font-size:14px}} td,th{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}}
.b{{fill:var(--card);stroke:var(--line);stroke-width:1.5}} .new{{stroke:var(--new);stroke-width:2}} .m{{fill:var(--ink2);font-size:11.5px}}
.pill{{font-size:12px;padding:1px 8px;border-radius:10px;border:1px solid currentColor}} .ok{{color:var(--ok)}} .warn{{color:var(--warn)}}
ul{{padding-left:20px}} li{{margin:4px 0}}
</style></head><body><main>
<h1>Open in Rerun, for whatever is plugged in</h1>
<p class="verdict"><b>Each plugged device's <em>Open in Rerun</em> button now opens its standard live view in the stock Rerun
viewer, started on demand.</b> Verified on the real D405, OBSBOT Tiny 4K, EMEET PIXY and fdcanusb + 6 moteus boards. Landed:
io-monitor <code>{IO_SHA}</code>, like_keras <code>{LK_SHA}</code> on <code>main</code>.
<span class="warn">One catch: the like_keras main checkout that RobotDx's view runs from is still behind <code>origin/main</code>
(see "Needs you"). Until it is moved, the button falls back to the system view and shows no pictures.</span></p>

<h2>Click → Rerun (real D405, headless)</h2>
<video src="{MEDIA}/hero.mp4" autoplay muted loop playsinline controls poster="{MEDIA}/usb-6-2-native.jpg"></video>
<p style="color:var(--ink2);font-size:13px">The real RobotDx page on the real D405: hover, click, "Opening Rerun…" (about 6.5 s while the
view process starts and attaches). Then the native viewer's own frames over about 8 s; the colour and depth change and the
timeline grows. Recorded headless: the page in headless Chrome, the viewer as Rerun's headless viewer, nothing on screen.
<a href="{MEDIA}/hero.gif">GIF fallback</a>.</p>

<h2>How it works</h2>
<div class="card">{SEAM}
<ul>
<li><b>The press</b> (<code>owner-buttons.js</code>, beside Start / Detach) posts the row. The host finds the USB device at or above
it, ensures its deployment (<code>lk start</code> when none runs), and starts or reuses one view per (deployment, part).</li>
<li><b>The view</b> is a like_keras system: <code>lk.attach(address)</code> with the data recorder in its recorder slot, and
Rerun as that recorder's backend. RobotDx never calls <code>rr.log</code> and never imports rerun.</li>
<li><b>The standard view per type falls out of the port types</b> (like_keras <code>rerun_view</code>, grown, not forked). An
Image is a 2D panel, depth with a CameraInfo is a 3D point cloud, and each field of the state is a time series. Logs, messages,
rates and the like_keras graph sit in tabs. Nothing is kept per rig or per device type.</li>
<li><b>Native first</b> (<code>rerun --connect</code>, your robot-sdk rule). The same view also serves Rerun's web viewer; the
page opens that only when the native binary is missing or <code>IO_DIAGNOSTICS_RERUN_OPEN=web</code>.</li>
</ul></div>

<h2>Each device's view (real hardware, read-only)</h2>
{''.join(cards)}
<section class="dev"><h3>The belt's fdcanusb 12038DC8: held by another process</h3><p>The netbelt dora node (pid 3212) holds it,
so the button is disabled and its tooltip carries that why. Nothing was opened or attached.</p>
{figure(f"{MEDIA}/usb-1-7-page.jpg", "The held adapter's header", "70%")}</section>
<section class="dev"><h3>Logi Webcam C920e: no driver claims it</h3><p>The press tried <code>lk start</code>, and robot_drivers'
registry refused: <code>no driver claims it (unclaimed device)</code>. The refusal shows inline. A webcam with a driver (the EMEET
PIXY above) works. This one needs a UVC driver match in robot_drivers, not a RobotDx change.</p>
{figure(f"{MEDIA}/usb-c920e-clicked.jpg", "The refusal, inline", "70%")}</section>

<h2>Proof</h2>
<div class="card"><table>
<tr><th>Check</th><th>Where</th><th>Result</th></tr>
<tr><td>A press on each kind present yields a recording with that device's streams, live. Read back with
<code>rerun rrd print</code>: colour and depth rows (D405 ≥ 30 in 15 s), picture rows (webcam ≥ 10), and every state field for
one board (≥ 100 rows) with no other board's lines. The blueprint has the 2D panels and the six TimeSeries views at those
paths.</td><td><code>tests/test_open_in_rerun_hardware.py</code> (opt-in <code>IO_DIAGNOSTICS_HARDWARE=1</code>)</td><td><span class="pill ok">3/3</span>
Red first on the real D405: a stream-on <code>set_config</code> whose writer left at once was retracted before the part stepped
on it. Green after the 1 s hold (<code>{IO_SHA}</code>).</td></tr>
<tr><td>The press: row → key and board focus (<code>can11</code>, never <code>can0</code>), one view reused per (deployment,
part), native <code>rerun --connect &lt;gRPC&gt;</code>, web and none modes, refusals with their why, the view ends when the
host lets go, and the route is page-only.</td><td><code>tests/test_rerun_open.py</code></td><td><span class="pill ok">7/7</span></td></tr>
<tr><td>Button states (running, not running, held, busy), the POST body, the note and the refusal.</td><td><code>tests/test_owner_buttons.js</code></td><td><span class="pill ok">33 checks</span></td></tr>
<tr><td>On the real page (fixture host): the button on a camera and a board, the click posts the row, the note, and the
palette's devices post the same press.</td><td><code>tests/test_rerun_link_page.js</code></td><td><span class="pill ok">14/14</span>, 3 runs</td></tr>
<tr><td>The like_keras backend: pictures by fields, one row per new frame, idle frames dropped, the point cloud under a Pinhole,
the device blueprint, focus, at most <code>image_hz</code> pictures, float depth as uint16 mm, and an attached reader surviving
an undecodable value.</td><td>like_keras <code>tests/test_rerun_device_view.py</code> (committed red first, 7d6de2e)</td><td><span class="pill ok">6/6</span></td></tr>
</table>
<p style="color:var(--ink2);font-size:13px">Pre-existing reds, not from this change, all checked on a clean origin/main:
io-monitor <code>test_host_api</code> (2: the <code>mouse</code> icon, a 500); like_keras native-build and timing tests
(<code>test_usecases</code> fails a different 6–7 each run, on main too).</p></div>

<h2>Stock parts used vs built</h2>
<div class="card"><table><tr><th>Piece</th><th>Stock part</th><th>Built here</th></tr>
<tr><td>Viewer, layouts</td><td>Rerun native viewer + blueprint API (Spatial2DView, Spatial3DView, TimeSeriesView, TextLogView, GraphView)</td><td>the device layout (one function)</td></tr>
<tr><td>Point cloud</td><td>Rerun back-projects a DepthImage under a Pinhole</td><td>log the Pinhole from CameraInfo</td></tr>
<tr><td>Getting the data</td><td>like_keras <code>lk.attach</code> + DataRecorder + Rerun backend</td><td>images by message fields, focus, image_hz</td></tr>
<tr><td>Starting the device</td><td><code>lk start</code> via the existing <code>launcher.ensure</code></td><td>nothing</td></tr>
<tr><td>Live pictures from an idle camera</td><td>driver_realsense PEP 0005 <code>set_config</code> stream switch; the camera contract's <code>identify</code></td><td>the loop that asks, and puts it back</td></tr>
<tr><td>Headless stills (report)</td><td><code>rerun --headless</code> + <code>ViewerClient.save_screenshot</code></td><td><code>docs/rerun_still.py</code></td></tr>
</table></div>

<h2>Decisions</h2>
<div class="card"><h3>Done and proved</h3><ul>
<li>Every device row with a like_keras deployment has the button. A press starts the deployment if needed and opens its view.
Evidence is above.</li>
<li>Board rows focus on their board. The held adapter is disabled with its why. An unknown device says the driver registry
refused it.</li></ul>
<h3>Decided for you (each undone with one <code>git revert</code>)</h3><ul>
<li><b>The header's recorder link is gone</b>, replaced by the button. The palette's "Open the cell in Rerun" still reads the
recorder's doc. Undo: <code>git revert {IO_SHA} b11e8bd</code> in io-monitor.</li>
<li><b>Native viewer by default, web as fallback.</b> Set <code>IO_DIAGNOSTICS_RERUN_OPEN=web</code> to flip it.</li>
<li><b>Live views keep at most 10 pictures a second per port, and depth as uint16 mm.</b> Measured first: 30/s float depth wrote
429 MB a minute and blocked the recorder. MCAP is still the backend that keeps everything. <code>Rerun(image_hz=…)</code> changes it.</li>
<li><b>A camera's view has no settings plots</b> (exposure and gain filled the grid). A device whose state is not pictures plots
every field.</li>
<li><b>An idle plug-in RealSense is switched on while its view is open and put back to idle when it closes.</b> Confirmed on the
D405: it read <code>color_enabled false</code> afterwards.</li>
<li><b>like_keras <code>attach</code> skips a value it cannot decode</b> instead of losing every port. A deployment on an older
robot_msgs used to kill the whole reader.</li>
<li>Decision record: <code>docs/peps/0022-open-in-rerun-starts-the-device-s-own.md</code>. It was renumbered from 0021, which
the connected-only lane took first.</li></ul>
<h3>Needs you</h3><ul>
<li><b>Move the like_keras main checkout to origin/main.</b> It holds one commit, 7a6aa65, that upstream already has under
another sha (da24e46), so it cannot fast-forward. Its only local edit is an auto <code>uv.lock</code> bump that origin also
carries. My reset was refused by the permission system, so run it yourself if you agree:
<code>git -C /home/bam/bam_ws/src/core/like_keras tag archive/like_keras-main-7a6aa65 7a6aa65 &amp;&amp; git -C /home/bam/bam_ws/src/core/like_keras checkout -- uv.lock &amp;&amp; git -C /home/bam/bam_ws/src/core/like_keras reset --keep origin/main</code>.
Until then, RobotDx's view runs the old like_keras. It falls back to the system view with no pictures, and the fdcanusb view goes
silent on the version skew.</li></ul>
<h3>Left</h3><ul>
<li>Point cloud on the real D405: needs its deployment restarted on today's robot_msgs (<code>lk stop</code> / <code>lk start</code>
of usb:8086:0b5b:130523071221). I did not restart it: another lane was measuring stream latency on it.</li>
<li>Logi C920e: needs a UVC driver match in robot_drivers.</li>
<li>Moteus board rows were not in today's tree (0/13 boards in the rig row). Focus is tested on the real bus through the view, and on
the row form <code>.../can11</code> in unit tests, but not clicked from a board row on the real page.</li>
<li>Pressing on a not-running device starts its deployment and leaves it running, as Start does.</li></ul>
<h3>Deliberately not done</h3><ul>
<li>No per-device-type blueprint table and no per-rig list: the port types decide the layout.</li>
<li>No commands to any motor or board: the bus view only subscribes.</li>
<li>No audit (not asked).</li></ul></div>
</main></body></html>"""
    OUT.write_text(page)
    print(OUT, len(page))


if __name__ == "__main__":
    main()
