#!/usr/bin/env python3
"""Builds reports/stream-latency-2026-12-11.html: live camera streams, before and after, on the real plugged-in cameras.

    /usr/bin/python3 /home/bam/bam_ws/src/core/io-monitor/docs/build_stream_latency_report.py

Reads the benchmark runs in bench/streams/ (tools/bench_streams.py) and writes the page into the MAIN checkout's reports/
(media beside it in reports/media/: the hero video, its GIF fallback, the before and after stills).
"""

from __future__ import annotations

import html
import json
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
MAIN = Path("/home/bam/bam_ws/src/core/io-monitor")
OUT = MAIN / "reports" / "stream-latency-2026-12-11.html"
BEFORE = HERE / "bench" / "streams" / "2026-12-11-7fffdf9-before.json"
AFTER = HERE / "bench" / "streams" / "2026-12-11-c0bda4c-after.json"

# The acceptance test's own run after the fix (tests/test_acceptance_foxglove_latency.py, 20:16, load average 65-106):
ACCEPTANCE_AFTER = {
    ("Intel RealSense D405", "color"): (5050, 23.2, "<= 100, passed"),
    ("Intel RealSense D405", "depth"): (5050, 22.3, "110.9"),
    ("OBSBOT Tiny 4K", "image"): (3266, 12.3, "294.2"),
    ("EMEET PIXY", "image"): (1208, 15.8, "257.8"),
}
FIRST_MS, P95_MS, FPS_MIN = 500, 100, 27.0


def cell(value, good) -> str:
    if value is None:
        return '<td class="na">not measurable</td>'
    return f'<td class="{"ok" if good else "bad"}">{html.escape(str(value))}</td>'


def rows() -> str:
    before = {c["camera"]: c for c in json.loads(BEFORE.read_text())["cameras"]}
    after = {c["camera"]: c for c in json.loads(AFTER.read_text())["cameras"]}
    out = []
    for name in ("Intel RealSense D405", "OBSBOT Tiny 4K", "EMEET PIXY"):
        for stream, a in after[name]["streams"].items():
            b = before[name]["streams"][stream]
            out.append(
                f"<tr><th>{html.escape(name)} · {stream}</th>"
                f"<td class='bad'>{b['first_paint_ms']:,} ms</td>{cell(f'{a['first_paint_ms']:,} ms', a['first_paint_ms'] <= FIRST_MS)}"
                f"<td class='bad'>≥ 2,000 ms*</td>{cell(f'{a['latency_p50_ms']:.0f} / {a['latency_p95_ms']:.0f} ms', a['latency_p95_ms'] <= P95_MS)}"
                f"<td class='bad'>{b['painted_fps']}</td>{cell(a['painted_fps'], a['painted_fps'] >= FPS_MIN)}"
                f"<td>{before[name]['cpu_pct_one_core']:.0f}% → {after[name]['cpu_pct_one_core']:.0f}%</td></tr>")
    return "\n".join(out)


def acceptance_rows() -> str:
    out = []
    for (name, stream), (first, fps, p95) in ACCEPTANCE_AFTER.items():
        out.append(f"<tr><th>{html.escape(name)} · {stream}</th>{cell(f'{first:,} ms', first <= FIRST_MS)}"
                   f"{cell(p95 if 'passed' in p95 else p95 + ' ms', 'passed' in p95)}{cell(fps, fps >= FPS_MIN)}</tr>")
    return "\n".join(out)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Stream latency</title>
<style>
:root { --bg:#fff; --fg:#1d1f24; --muted:#5d6470; --line:#e3e6ea; --ok:#1f7a3a; --okbg:#e7f5ec; --bad:#a3271f; --badbg:#fbe9e7; --code:#f4f5f7; }
@media (prefers-color-scheme: dark) { :root { --bg:#16181c; --fg:#e7e9ed; --muted:#9aa2ad; --line:#2c3038; --ok:#6fd08f; --okbg:#173022; --bad:#ff8a80; --badbg:#3a1d1b; --code:#22252b; } }
body { background:var(--bg); color:var(--fg); font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; margin:0; }
main { max-width: 1060px; margin: 0 auto; padding: 24px 16px 64px; }
h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 18px; margin: 32px 0 8px; border-bottom: 1px solid var(--line); padding-bottom: 4px; }
.verdict { font-size: 17px; font-weight: 600; margin: 12px 0; } .muted { color: var(--muted); }
table { border-collapse: collapse; width: 100%; font-size: 13.5px; margin: 8px 0; } th, td { border: 1px solid var(--line); padding: 5px 8px; text-align: left; }
thead th { background: var(--code); } td.ok { background: var(--okbg); color: var(--ok); font-weight: 600; } td.bad { background: var(--badbg); color: var(--bad); } td.na { color: var(--muted); }
code, pre { background: var(--code); border-radius: 4px; font: 12.5px ui-monospace, monospace; } code { padding: 1px 4px; } pre { padding: 10px; overflow-x: auto; }
video, img { max-width: 100%; border: 1px solid var(--line); border-radius: 6px; } .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 720px) { .pair { grid-template-columns: 1fr; } table { font-size: 12px; } }
li { margin: 3px 0; } .chain { font: 12.5px ui-monospace, monospace; }
</style></head><body><main>
<h1>Live streams: from snapshots to the camera's own rate</h1>
<p class="muted">io-monitor (RobotDx) · 2026-12-11 · the real D405, OBSBOT Tiny 4K and EMEET PIXY on bam-GPU · read-only, nothing commanded</p>
<p class="verdict"><b>Latest (2026-12-12): see "dora + Foxglove WS" just below.</b></p>
__DORA__
<p class="muted"><b>First pass (20:30):</b> The D405 now streams colour + depth at the camera's rate with ~35-70 ms capture-to-paint (was one picture every 4.5 s);
the OBSBOT and PIXY went from 0.1-0.5 to 12-19 pictures a second. Foxglove level is <b>not</b> met on every line: the first picture
still takes 1-5 s (cold camera start), the 1080p UVC cameras sit at 120-300 ms, and CAN-board state is not streamed at all.</p>
<p class="muted">Every number below was taken with the workstation at load average 50-200 on 24 cores (other agents' sims, tests and
builds, and several OOM kills during the session). They swing run to run: the same D405 measured p95 59 ms in one run and 111 ms in the next.</p>

<h2 id="foxglove-model">Second pass, 22:00: the Foxglove model</h2>
<p class="verdict">__FOX_VERDICT__</p>
<div class="pair"><figure><video controls autoplay muted loop playsinline poster="media/stream-latency-2026-12-11-fox-d405.png">
<source src="media/stream-latency-2026-12-11-fox-d405.mp4" type="video/mp4"><img src="media/stream-latency-2026-12-11-fox-d405.gif" alt="clicking the D405 row: the picture is there at once"></video>
<figcaption class="muted">Clicking the D405's row (headless Chrome, the real app, this lane's host): the warm watch already holds
the frames, so the page paints at once and streams colour + depth.</figcaption></figure>
<figure><video controls autoplay muted loop playsinline poster="media/stream-latency-2026-12-11-fox-can.png">
<source src="media/stream-latency-2026-12-11-fox-can.mp4" type="video/mp4"><img src="media/stream-latency-2026-12-11-fox-can.gif" alt="a CAN board's State tab updating live"></video>
<figcaption class="muted">Clicking CAN 11 under fdcanusb 272813EF: its state (position, velocity, torque, temperature, voltage, fault)
pushed ~24 times a second, read-only.</figcaption></figure></div>
<p>The acceptance test, unchanged, three runs back to back (load average __LOAD__ on 24 cores); each cell is the median of the
three, before = the first pass's run (the table further down):</p>
<table><thead><tr><th>line</th><th>first value ≤ 500 ms<br><span class="muted">before → after</span></th>
<th>capture → paint p95 ≤ 100 ms</th><th>rate ≥ 27 fps (state ≥ 10 Hz)</th><th>verdict (runs passed)</th></tr></thead><tbody>
__FOX_ROWS__
</tbody></table>
<p class="chain">now: the camera's deployment streams while it runs → the host keeps ONE warm watch per running deployment (no page
needed) → the watch holds the newest frame and writes it only while a page or client wants it → the page subscribes: first picture =
the next frame</p>
<ul>
<li><b>Warm watches</b> (host.py <code>_warm_streams</code>): every like_keras component deployment that answers gets its watch at host
start, kept without a page's beat; <code>.wanted</code> (touched by a beat or a frame / state client) decides whether it draws.</li>
<li><b>The camera's own JPEG</b>: robot_msgs 0.39 <code>CompressedImage</code>, robot_components <code>CameraComponent.compressed</code>,
driver_obsbot streaming MJPEG for the deployment's life (OBSBOT 30.2/s, 154 kB a frame; PIXY 19.9/s, 345 kB); the watch writes the
bytes as is.</li>
<li><b>Board state pushed</b>: every component declares a watch; a non-camera part's watch prints its <code>current_state</code> (≤ 30/s,
monotonic stamps moved to the epoch); <code>GET /api/v1/reading/stream</code> pushes each reading; the State tab paints it per animation
frame and logs it. The CAN boards became readable again after driver_moteus moved to robot_msgs' Config names (deployed 7edcc21).</li>
<li><b>Fewer drops</b>: the MJPEG pacer caps at 60 fps (a 30 fps cap dropped every jittered frame of a 30 fps camera), the page decodes
at the panel's size, parses the stream in one pass. The SocketCAN interface row is <code>net-can0</code> (was <code>can0</code>, which the
test took for a board).</li>
</ul>
<p><b>Still failing, and why:</b></p>
<ul>__FOX_LEFT__</ul>
<p class="muted">Cost while nobody looks (warm, reading only): OBSBOT watch ~10 % of a core, PIXY ~9 %, D405 ~17 %, each board's state
watch &lt; 1 %; the UVC deployments themselves went from ~5 % idle to ~30 % streaming (decode for current_state). Decision record:
docs/peps/0025 (supersedes 0024). The open bug below (the D405's switch ignoring "off") no longer reproduces: on driver_realsense
8ed26ce + robot_components 4e80ffc, off answers and the frames stop (0-byte images).</p>

<h2>The D405 page now (first pass)</h2>
<video controls autoplay muted loop playsinline poster="media/stream-latency-2026-12-11-d405-after.png">
<source src="media/stream-latency-2026-12-11-d405.mp4" type="video/mp4"><img src="media/stream-latency-2026-12-11-d405.gif" alt="the D405 State page streaming colour and depth"></video>
<p class="muted">Headless Chrome on the real app (this branch's host), clicking the D405's row with the State tab open: colour + depth
at the camera's rate. GIF fallback: <a href="media/stream-latency-2026-12-11-d405.gif">media/stream-latency-2026-12-11-d405.gif</a>.</p>
<div class="pair"><figure><img src="media/stream-latency-2026-12-11-d405-before.png" alt="before"><figcaption class="muted">Before: one
cold snapshot every ~4.5 s, first one 8.6 s after the click.</figcaption></figure>
<figure><img src="media/stream-latency-2026-12-11-d405-after.png" alt="after"><figcaption class="muted">After: the same page streaming
colour and depth.</figcaption></figure></div>

<h2>Before / after (same ruler, tools/bench_streams.py)</h2>
<table><thead><tr><th>stream</th><th colspan="2">first picture after the click</th><th colspan="2">capture → paint p50 / p95</th>
<th colspan="2">painted fps (sensor 30)</th><th>CPU, one core</th></tr>
<tr><th></th><th>before</th><th>after</th><th>before</th><th>after</th><th>before</th><th>after</th><th>before → after</th></tr></thead>
<tbody>
__ROWS__
</tbody></table>
<p class="muted">Before = origin/main 7fffdf9 (bench/streams/2026-12-11-7fffdf9-before.json); after = lane c0bda4c
(bench/streams/2026-12-11-c0bda4c-after.json). *The old page drew an &lt;img&gt; of the MJPEG URL and could not say how old a
picture was; each was a snapshot taken up to one 2 s period plus a 1-3 s cold start earlier. CPU counts the host, its watches and the
camera's deployment (the before D405 figure includes the camera streaming on after an earlier look: see the open bug below).
Thresholds (Zach's, fixed): first picture ≤ 500 ms, p95 ≤ 100 ms, painted fps ≥ 27.</p>

<h2>The acceptance test</h2>
<pre>env -u VIRTUAL_ENV /usr/bin/python3 -m pytest -q /home/bam/bam_ws/src/core/io-monitor/tests/test_acceptance_foxglove_latency.py</pre>
<p>Committed red first (17d3e46) against origin/main: every camera failed every line, the CAN-board line found no row. Its run after the fix:</p>
<table><thead><tr><th>stream</th><th>first picture ≤ 500 ms</th><th>p95 ≤ 100 ms</th><th>fps ≥ 27</th></tr></thead><tbody>
__ACCEPT__
<tr><th>CAN board state ≥ 10 Hz, p95 ≤ 100 ms</th><td class="bad" colspan="3">FAIL: the tree shows no CAN board row (the fdcanusb's deployment
answers with an older robot_msgs: "schema hash … is not control/ServoConfig's"), and nothing streams board state to the page yet</td></tr>
</tbody></table>
<p>Still <b>4 failed</b>. The thresholds were not touched. The driver was made stricter once (a blank canvas no longer counts as a
first picture).</p>

<h2>What was slow, and what changed</h2>
<p class="chain">before: click → beat → watch (new process) → every 2 s: connect, <b>identify</b> → part: holder scan 0.9-2.3 s, pipeline start
0.8-2 s, settle 1 s, one frameset, stop → PNG/JPEG file → stdout → host → MJPEG polled every 40 ms → &lt;img&gt;</p>
<p class="chain">after: click → beat → watch → ONE subscription; the part keeps streaming (set_config switch, or identify each second keeps a 3 s
viewer window) → every new frame: JPEG per stream on its own thread → host wakes the MJPEG on the record → canvas paints the newest,
logs capture stamp vs paint time</p>
<ul>
<li><b>Snapshot polling → streaming while a page looks</b> (plugins/component_subscriber.py <code>view</code>, <code>watch</code>, <code>unview</code>).
The D405 uses driver_realsense's own stream switch (landed on its main the same afternoon); RobotDx switches it on and a sentinel switches
it off when the watch ends. The OBSBOT and PIXY use a viewer window (driver_obsbot abe94de: identify keeps the stream open 3 s).</li>
<li><b>like_keras A81</b> (3b822b3): a reader that falls behind gets each port's newest value instead of being dropped. The D405
deployment publishes ~80 Images a second; RobotDx's reader was dropped every ~2 s and the picture froze.</li>
<li><b>Host</b>: MJPEG wakes on each frame record (no 40 ms poll), 30 fps by default, stamps each part, never serves a frame older than
1.5 s as live (a picture from an earlier look was being shown as the first frame).</li>
<li><b>Page</b>: the Stream panel is a canvas fed by a fetch stream reader (decode off the main thread, paint only the newest) that logs
<code>window.IOLatencyLog</code>.</li>
<li><b>Drawing</b>: depth through a 256-entry Turbo table (was ~40 ms a frame), JPEG previews at most 1280 wide, the OBSBOT/PIXY watch in
the driver's deployed env (Pillow JPEG instead of a stdlib PNG, no <code>uv run</code> resolve per watch).</li>
</ul>

<h2>Not at Foxglove level, and why</h2>
<ul>
<li><b>First picture 1-5 s (target 500 ms).</b> The deployments are idle until a viewer asks (robot_drivers PEP 0006), so the click pays
a cold camera start: the driver's holder scan (every process's open files, 0.9-2.3 s under this load), the pipeline start (0.8-2 s) and,
for the D405, a component restart (the stream switch is the restart tier). Foxglove assumes the node is already publishing.
Reaching 500 ms needs the camera streaming before the click: Zach's call (it holds the camera's nodes and costs USB + CPU with nobody looking).</li>
<li><b>OBSBOT / PIXY: 12-19 fps, p95 195-365 ms.</b> Each 1920×1080 frame crosses like_keras raw (6 MB bgr8) and is JPEG-encoded in the
watch: ~185 MB/s through Python at 30 fps. Foxglove ships compressed frames. The fix is upstream: the driver publishing its camera's own
MJPEG (a CompressedImage port), not more tuning here.</li>
<li><b>D405 colour passes latency and, in one run, fps (27.2); depth p95 60-111 ms.</b> Under lighter load it holds; under load 100+ the
deployment's 50 Hz tick and the extra hops (watch file + stdout + host) add the tail. Removing that hop (the page subscribing to the
deployment, e.g. Foxglove's WebSocket protocol via foxglove-sdk) is the next structural step.</li>
<li><b>CAN-board state: not done.</b> The page polls <code>/api/v1/reading</code> once a second and the servo plugin reads its boards on the
diagnose period; the live fdcanusb deployment cannot be read right now (robot_msgs ServoSettings → ServoConfig rename in flight on its main).</li>
</ul>

<h2>Open bug found (not mine to fix)</h2>
<p>driver_realsense 8ed26ce + robot_components 3f1c198, live on the D405: <code>set_config(color_enabled=False, depth_enabled=False)</code> is
answered <code>restarted</code>, current_config says off, and the camera keeps streaming (152 frames in 3 s). So after a look the D405 can
keep streaming until its deployment restarts. RobotDx's sentinel sends the contract's off; the switch has to honour it.</p>
</main></body></html>
"""


# The second pass (the Foxglove model, PEP 0025): the acceptance test's own driver output, three runs, saved by
# tools in the lane (the JSON lines the test prints with -s), plus the load average at each run's start.
FOX = HERE / "bench" / "streams" / "2026-12-11-foxglove-acceptance.json"
FOX_BEFORE = {"Intel RealSense D405 · color": (5050, "≤ 100", 23.2), "Intel RealSense D405 · depth": (5050, 110.9, 22.3),
              "OBSBOT Tiny 4K · image": (3266, 294.2, 12.3), "EMEET PIXY · image": (1208, 257.8, 15.8),
              "CAN board · state": (None, None, None)}
FOX_LEFT = """
<li><b>EMEET PIXY fps (~19, needs 27) and p95 (median 167 ms, 132-224 across runs).</b> The camera itself delivers ~20 frames a second at this room's light:
it runs auto exposure in aperture-priority mode, which stretches the frame time (measured at its like_keras port, before RobotDx:
19.9/s, stamp-to-port lag median 49 ms / p95 82 ms, against the OBSBOT's 30.2/s and 20 / 38 ms). The fps line is the sensor's; making
it 30 means writing the camera's exposure (manual, &lt; 33 ms), which changes the picture: Zach's call. The p95 follows the same longer
exposure plus a 345 kB frame to decode.</li>
<li><b>Painted fps, D405 (median 24-25) and OBSBOT (26.7), against 27.</b> Each run swings 21-29 fps with the load (73-86 here):
the camera's frames reach the watch at 28-30/s, so the loss is in the hops after it, run by processes competing for CPU: the D405's
watch encodes two JPEGs per frameset in Python, the host relays every frame through its own Python process (file + stdout + MJPEG), and
headless Chrome decodes and the test's own hashing reads the canvas every animation frame. In this session the best runs passed (D405
27.3-28.1, OBSBOT 28.7). Next step if it must hold under this load: the page reading frames straight from the deployment (foxglove-sdk
WebSocket, like_keras A82/A85) instead of through the host.</li>
"""


def fox_rows() -> tuple[str, str, str]:
    import statistics

    data = json.loads(FOX.read_text())
    out, passed_all = [], []
    for line, runs in data["lines"].items():
        first = statistics.median([run["first_ms"] for run in runs])
        p95 = statistics.median([run["p95_ms"] for run in runs])
        rate = statistics.median([run["rate"] for run in runs])
        need = 10.0 if line.endswith("state") else FPS_MIN
        ok = [run["first_ms"] <= FIRST_MS and run["p95_ms"] <= P95_MS and run["rate"] >= need for run in runs]
        before = FOX_BEFORE.get(line, (None, None, None))
        was = lambda value, unit="": (f"{value} → " if isinstance(value, str) else f"{value:,}{unit} → ") if value is not None else "none → "  # noqa: E731
        out.append(f"<tr><th>{html.escape(line)}</th>"
                   f"{cell(was(before[0], ' ms') + f'{first:,.0f} ms', first <= FIRST_MS)}"
                   f"{cell(was(before[1], ' ms') + f'{p95:.0f} ms', p95 <= P95_MS)}"
                   f"{cell(was(before[2]) + f'{rate:.1f}', rate >= need)}"
                   f"{cell(f'{sum(ok)} of {len(ok)}', all(ok))}</tr>")
        passed_all.append(sum(ok) >= 2)
    verdict = ("CAN-board state now streams like Foxglove (every line, every run: first value ~0.26 s, ~22 updates a second, p95 ~32 ms), "
               "and every camera's first picture is under 500 ms (was 1.2-5 s). Capture-to-paint p95 is under 100 ms for the D405 and the "
               "OBSBOT. Still red: painted fps (D405 24-25, OBSBOT 26.7 against 27; PIXY ~19, its own exposure) and the PIXY's p95. "
               "Load average 73-86 on 24 cores throughout.")
    return "\n".join(out), verdict, ", ".join(data["load"])


# The third pass (2026-12-12): every device deployment on like_keras's dora backend, read straight from its data recorder's
# Foxglove WebSocket by a raw Foxglove client in headless Chrome (bench/foxglove_ws_driver.js via tools/bench_foxglove_ws.py),
# no RobotDx and no Python relay in between. Three runs per line and backend, under the machine's load at the time.
DORA_RUNS = {"inproc": ["2026-12-12-foxglove-inproc.json", "2026-12-12-foxglove-inproc-d405.json"],
             "dora": ["2026-12-12-foxglove-dora.json", "2026-12-12-foxglove-dora-d405.json"]}
LINES = [("Intel RealSense D405", "color"), ("Intel RealSense D405", "depth"), ("OBSBOT Tiny 4K", "image"),
         ("EMEET PIXY", "image"), ("CAN board", "state")]


def dora_runs(label: str) -> dict[tuple[str, str], list[dict]]:
    found: dict[tuple[str, str], list[dict]] = {}
    for name in DORA_RUNS[label]:
        rows = json.loads((HERE / "bench" / "streams" / name).read_text())["rows"]
        d405_file = "d405" in name
        for row in rows:
            if "streams" not in row or (row["what"] == "Intel RealSense D405") != d405_file:
                continue  # WHY: the D405 lines come from the runs with the CAN deployment stopped (its rack lock starves it)
            for stream, got in row["streams"].items():
                found.setdefault((row["what"], stream), []).append({**got, "load": row["load_average"],
                                                                     "cpu": row["cpu_percent"], "topic": row["topics"][stream]})
    return found


def dora_rows() -> str:
    import statistics

    runs = {label: dora_runs(label) for label in DORA_RUNS}
    out = []
    for line in LINES:
        need = 10.0 if line[1] == "state" else FPS_MIN
        cells = []
        for label in ("inproc", "dora"):
            got = runs[label].get(line, [])
            if not got:
                cells.append('<td class="muted" colspan="5">not measured</td>')
                continue
            first = statistics.median([g["first_paint_ms"] if g["first_paint_ms"] is not None else 1e9 for g in got])
            p95 = statistics.median([g["p95_ms"] if g["p95_ms"] is not None else 1e9 for g in got])
            fps = statistics.median([g["painted_fps"] for g in got])
            cpu = statistics.median([g["cpu"] for g in got])
            passed = sum(g["pass"] for g in got)
            show = lambda v, f: "none" if v >= 1e9 else f.format(v)  # noqa: E731
            cells += [cell(show(first, "{:,.0f} ms"), first <= FIRST_MS), cell(show(p95, "{:.0f} ms"), p95 <= P95_MS),
                      cell(f"{fps:.1f}", fps >= need), cell(f"{passed} of {len(got)}", passed == len(got)),
                      f"<td>{cpu:.0f} %</td>"]
        out.append(f"<tr><th>{html.escape(line[0])} · {line[1]}</th>{''.join(cells)}</tr>")
    return "\n".join(out)


DORA = """
<h2 id="dora-foxglove">dora + Foxglove WS, 2026-12-12 06:00</h2>
<p class="verdict"><b>All four device deployments now run on like_keras&#x27;s dora backend, and the browser reads each one straight from
its data recorder&#x27;s Foxglove WebSocket: no RobotDx, no Python relay.</b> On dora the D405 passes every line in 3 of 3 runs (first
picture 54-398 ms, p95 29-56 ms, 28-29 fps, against inproc&#x27;s 20-24 fps and p95 108-143 ms on the same recorder). The CAN board passes 2
of 3 (p95 35-101 ms; inproc 0 of 3, p95 106-166 ms). Still red: the OBSBOT&#x27;s painted fps (23-27: Chrome decoding 1080p JPEGs; it
receives 29-30 a second) and the PIXY (its own ~19.6 fps at this light). Load average 84-103 on 24 cores throughout.</p>
<div class="pair"><figure><video controls autoplay muted loop playsinline poster="media/stream-latency-2026-12-12-dora-d405.png">
<source src="media/stream-latency-2026-12-12-dora-d405.mp4" type="video/mp4"><img src="media/stream-latency-2026-12-12-dora-d405.gif" alt="the D405's colour JPEG painted from its dora deployment's Foxglove WebSocket"></video>
<figcaption class="muted">The D405 on dora, colour from <code>owner.part.current_state/compressed</code>, painted by a raw Foxglove client in headless
Chrome (recorded while measuring; the cell&#x27;s lights were off, 05:50).</figcaption></figure>
<figure><video controls autoplay muted loop playsinline poster="media/stream-latency-2026-12-12-dora-obsbot.png">
<source src="media/stream-latency-2026-12-12-dora-obsbot.mp4" type="video/mp4"><img src="media/stream-latency-2026-12-12-dora-obsbot.gif" alt="the OBSBOT's own MJPEG from its dora deployment"></video>
<figcaption class="muted">The OBSBOT on dora, its own MJPEG (<code>owner.part.compressed</code>) as is, the same client. Dark room: the pictures are real.</figcaption></figure></div>
<p>Each cell is the median of three runs; a line passes a run when first picture ≤ 500 ms, capture → paint p95 ≤ 100 ms and painted fps
≥ 27 (state ≥ 10 Hz). CPU: the deployment&#x27;s whole process tree, percent of one core. Same browser client and thresholds for both backends.
The D405 lines run the same like_keras code (A95) on both, with the CAN deployment stopped; the OBSBOT, PIXY and CAN inproc runs are the
v1 lane&#x27;s live deployments (inproc, A90/A91, recorder at 10 Hz) just before the switch. For reference, the RobotDx acceptance test
(MJPEG through the host) at 04:46, load 78-88: D405 nothing painted, OBSBOT 856 ms / 226 ms / 17.5 fps, PIXY 724 ms / 203 ms / 19 fps,
no CAN row.</p>
<table><thead><tr><th rowspan="2">line</th><th colspan="5">inproc (lk run, recorder in the process)</th><th colspan="5">dora (lk run --transport dora)</th></tr>
<tr><th>first</th><th>p95</th><th>fps</th><th>runs passed</th><th>CPU</th><th>first</th><th>p95</th><th>fps</th><th>runs passed</th><th>CPU</th></tr></thead>
<tbody>__DORA_ROWS__</tbody></table>
<h3>What runs where now</h3>
<ul>
<li><b>One data recorder component, both backends</b> (like_keras A95). Under inproc it runs on its own drain thread in the deployment&#x27;s
process; under dora in a node of its own (<code>lk_recorder</code>), fed every component&#x27;s Arrow outputs over dora&#x27;s shared memory. The
Foxglove WebSocket is that component&#x27;s Foxglove backend (A82-A91, foxglove-sdk); no Foxglove code knows which backend runs it.</li>
<li><b>Each frame as it arrives.</b> The recorder used to send only on its 10 Hz frame (up to 100 ms late, in bursts); now the sink wakes
its drain on every message, on both backends.</li>
<li><b>JPEG once, lazily.</b> A raw picture channel gets a sibling <code>&lt;topic&gt;/compressed</code>, encoded in the recorder only while a
client subscribes. WHY: Chrome took only ~10 raw 640x480 frames a second off the WebSocket at this load (seconds behind, WebGL painting
or not); the same camera as JPEG paints at 28-29. The OBSBOT and PIXY send their own MJPEG, passed through untouched.</li>
<li><b>Nothing is copied for nobody.</b> On dora an output only the gateway or the recorder reads is sent only while one of them wants it
(an attach client or a Foxglove client subscribed). Without this the OBSBOT&#x27;s 6 MB raw frames, copied into dora for nobody, held its
own node to 12 pictures a second (inproc kept 30); with it, 29-30.</li>
<li><b>Started the like_keras way:</b> <code>lk run / lk start &lt;device&gt; --transport dora</code>: a private dora 1.2.0 coordinator and daemon
per deployment, the gateway serving the name the launcher holds, each node building the part again through robot_drivers&#x27; resolver
(and the moteus owner&#x27;s rack locks handed from the launcher to the node: <code>Target.release</code>).</li>
</ul>
<h3>Still red, and why</h3>
<ul>
<li><b>OBSBOT painted fps 23-27 (needs 27), p95 101-139 ms.</b> It now arrives at 29-30 a second, 1-2 ms after the recorder writes it;
the page drops frames while Chrome decodes 1920x1080 JPEGs on a machine at load 90-100. Next: ask the camera for a smaller MJPEG mode,
or decode at the panel&#x27;s size.</li>
<li><b>EMEET PIXY ~19.6 fps.</b> The camera&#x27;s own rate at this light (aperture-priority exposure, as in the second pass): no
backend changes it.</li>
<li><b>The D405 starves while the fdcanusb deployment runs</b> (both backends, and RobotDx before): driver_moteus&#x27; owner holds the rack
bus lock exclusively for its life and driver_realsense needs it shared for every read (<code>read_config refused: BusLockHeld</code>). The
D405 lines above were measured with the CAN deployment stopped. A driver fix, not a transport one.</li>
<li><b>dora costs more CPU</b> than inproc (D405 52-58 % vs 22-26 %; three to four Python processes plus the private dora): the price of
process isolation. The Foxglove server itself is not the bottleneck (frames leave it 1-2 ms after they arrive), so no Rust port yet.</li>
<li><b>The PIXY on inproc</b> was advertised as JSON (<code>sensor/CompressedImage</code>, not foxglove.CompressedImage) in the v1 lane&#x27;s run:
its inproc p95 (371-955 ms) is that, not the backend.</li>
</ul>
"""


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    rows_html, verdict, load = fox_rows()
    OUT.write_text(PAGE.replace("__DORA__", DORA.replace("__DORA_ROWS__", dora_rows())).replace("__ROWS__", rows()).replace("__ACCEPT__", acceptance_rows()).replace("__FOX_ROWS__", rows_html)
                   .replace("__FOX_VERDICT__", html.escape(verdict)).replace("__LOAD__", load).replace("__FOX_LEFT__", FOX_LEFT))
    print(OUT)


if __name__ == "__main__":
    main()
