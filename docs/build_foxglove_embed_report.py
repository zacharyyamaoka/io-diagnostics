#!/usr/bin/env python3
"""Build reports/foxglove-embed-v1-2026-12-12.html: RobotDx v1, an embedded Foxglove viewer per device (PEP 0027).

    python3 /home/bam/bam_ws/src/core/io-monitor/docs/build_foxglove_embed_report.py

Reads the measured JSON under reports/media/foxglove-embed-v1/data/ (bench_embed.js, bench/streams_driver.js,
prove_publish.js) and links the captures beside it; writes the page into the MAIN checkout's reports/.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

MAIN = Path("/home/bam/bam_ws/src/core/io-monitor")
MEDIA = MAIN / "reports" / "media" / "foxglove-embed-v1"
OUT = MAIN / "reports" / "foxglove-embed-v1-2026-12-12.html"
REL = "media/foxglove-embed-v1"


def load(name: str) -> dict:
    try:
        return json.loads((MEDIA / "data" / name).read_text())
    except (OSError, ValueError):
        return {}


def p95(values: list[float]) -> float | None:
    ordered = sorted(v for v in values if v is not None)
    return round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered) + 0.999999) - 1)], 1) if ordered else None


def cell(value, limit, better: str, unit: str) -> str:
    if value is None:
        return '<td class="na">not measured</td>'
    ok = value <= limit if better == "low" else value >= limit
    return f'<td class="{"ok" if ok else "bad"}">{value:g} {unit}</td>'


def rows() -> list[str]:
    out = []

    def robotdx(name: str, file: str, stream: str):
        data = load(file)
        s = (data.get("streams") or {}).get(stream) or {}
        lat = ((data.get("latency") or {}).get(stream) or {}).get("samples") or []
        return s.get("first_paint_ms"), s.get("painted_fps"), p95(lat)

    def embed(file: str, topic: str):
        data = load(file)
        s = (data.get("streams") or {}).get(topic) or {}
        lat = (data.get("latency") or {}).get(topic) or {}
        return s.get("first_paint_ms"), s.get("painted_fps"), lat.get("p95"), data.get("error")

    for label, rfile, rstream, efile, etopic in (
            ("OBSBOT Tiny 4K (1080p JPEG)", "rdx_usb-1-2.json", "image", "emb_obsbot.json", "owner.part.compressed"),
            ("EMEET PIXY (raw 1080p, peer's recorder without A90)", "rdx_usb-5-1.json", "image", "emb_pixy.json", "owner.part.current_state"),
            ("RealSense D405 colour (raw 848x480, dora lane)", "rdx_d405.json", "color", "emb_d405.json", "owner.part.current_state")):
        r_first, r_fps, r_p95 = robotdx(label, rfile, rstream)
        e_first, e_fps, e_p95, error = embed(efile, etopic)
        note = "the viewer's tab crashed (6 MB frames)" if error and "crash" in error else ""
        if "D405" in label:  # WHY a note: neither paint counter saw its raw RawImage frames (1 hash change, 0 uploads)
            received = (load(efile).get("received") or {}).get(etopic) or {}
            note = (f"received {received.get('msgs_per_s', '?')} frames/s; painted not measurable (one pixel-hash change, "
                    "no counted GPU upload); the screenshot shows live colour + depth")
        out.append(f"<tr><th>{html.escape(label)}</th>"
                   f"{cell(r_first, 500, 'low', 'ms')}{cell(r_fps, 27, 'high', 'fps')}{cell(r_p95, 100, 'low', 'ms')}"
                   + (f'<td class="{'bad' if 'crash' in note else 'na'}" colspan="3">{note}</td>' if note else
                      f"{cell(e_first, 500, 'low', 'ms')}{cell(e_fps, 27, 'high', 'fps')}{cell(e_p95, 100, 'low', 'ms')}")
                   + "</tr>")
    bus = load("emb_bus.json").get("state") or {}
    board = bus.get("fdcanusb_272813EF.can11.current_state") or {}
    rdx = load("rdx_can11.json")
    samples = ((rdx.get("latency") or {}).get("state") or {}).get("samples") or []
    out.append("<tr><th>CAN 11 board state (fdcanusb 272813EF)</th>"
               f"{cell(((rdx.get('latency') or {}).get('state') or {}).get('first_ms'), 500, 'low', 'ms')}"
               f"{cell(round(len(samples) / 10, 1) if samples else None, 10, 'high', 'Hz')}{cell(p95(samples), 100, 'low', 'ms')}"
               f"{cell(board.get('first_ms'), 500, 'low', 'ms')}{cell(board.get('updates_per_s'), 10, 'high', 'Hz')}"
               f"{cell(board.get('p95'), 100, 'low', 'ms')}</tr>")
    return out


def figure(src: str, caption: str) -> str:
    return (f'<figure><a href="{REL}/{src}"><img src="{REL}/{src}" alt="{html.escape(caption)}" loading="lazy"></a>'
            f"<figcaption>{caption}</figcaption></figure>")


def main() -> None:
    publish = load("pub_obsbot.json")
    answers = [r.get("text") for r in ((publish.get("after") or {}).get("said") or {}).get("owner.part.response", [])
               if "identify" not in (r.get("text") or "").lower()]
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RobotDx Foxglove Embed v1</title>
<style>
:root {{ --bg:#f7f8fa; --fg:#1b1f24; --muted:#5d6673; --line:#dde1e6; --ok:#1f7a45; --bad:#b3261e; --card:#fff; --accent:#2f6fdf; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#14171b; --fg:#e6e9ee; --muted:#98a2b0; --line:#2c323a; --ok:#4cc38a; --bad:#ff8a80; --card:#1c2026; --accent:#6b9cff; }} }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui,sans-serif; }}
main {{ max-width:1100px; margin:0 auto; padding:24px 16px 64px; }}
h1 {{ font-size:24px; margin:0 0 4px; }} h2 {{ font-size:18px; margin:32px 0 8px; border-bottom:1px solid var(--line); padding-bottom:4px; }}
.verdict {{ background:var(--card); border:1px solid var(--line); border-left:4px solid var(--accent); padding:12px 16px; border-radius:6px; }}
video, img {{ max-width:100%; border:1px solid var(--line); border-radius:6px; display:block; }}
figure {{ margin:12px 0; }} figcaption {{ color:var(--muted); font-size:13px; margin-top:4px; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:12px; }}
table {{ border-collapse:collapse; width:100%; font-size:14px; background:var(--card); }}
th, td {{ border:1px solid var(--line); padding:6px 8px; text-align:left; vertical-align:top; }}
td.ok {{ color:var(--ok); font-weight:600; }} td.bad {{ color:var(--bad); font-weight:600; }} td.na {{ color:var(--muted); }}
code {{ font-size:13px; }} .muted {{ color:var(--muted); }}
.scroll {{ overflow-x:auto; }}
</style></head><body><main>
<h1>RobotDx v1: an embedded Foxglove viewer per device</h1>
<p class="muted">2026-12-12 · io-monitor <code>prototypes/foxglove-embed/</code> · PEP 0027 · like_keras A90, A91 · real hardware, headless Chrome</p>
<div class="verdict"><b>The path works end to end; the embed is not faster than RobotDx's own page yet.</b> RobotDx's device list → each
deployment's advertised Foxglove WebSocket → a per-type layout → live panels → a Publish back into the camera's component, all on the
real devices. Choice: <b>Foxglove's official embed</b> (<code>@foxglove/embed</code>, parent-owned connection); it needs the org sign-in,
so the live proof runs on <b>self-hosted Lichtblick</b> with the same layouts. Measured against the latency ruler, the embed misses
every threshold (first picture 3-5 s, 13-18 fps for a 1080p JPEG, p95 ~120 ms).</div>

<h2>Hero: pick a device, get its live view in the embedded viewer</h2>
<video src="{REL}/hero.mp4" controls autoplay muted loop playsinline poster="{REL}/publish-obsbot.png"></video>
<p class="muted">OBSBOT selected in the left list → Lichtblick loads its layout (picture, config in effect, Publish, the camera's answer) →
"Send to the camera" → the component's answer arrives in the viewer. The room is dark (lights off at 05:00), so the picture is too.
GIF fallback: <a href="{REL}/hero.gif">hero.gif</a>.</p>

<h2>Per device type</h2>
<div class="grid">
{figure("embed-obsbot.png", "Camera (OBSBOT): its own JPEG as foxglove.CompressedImage (like_keras A90), config in effect, Publish set_config")}
{figure("embed-d405.png", "RGBD camera (D405, on the dora lane's recorder): colour + depth side by side, the stream-switch Publish")}
{figure("embed-canbus.png", "CAN bus (fdcanusb 272813EF): per board a Plot (position in degrees, velocity, temperature) beside its Raw Messages; no Publish")}
{figure("official-embed-signin.png", "Viewer = Foxglove (official embed): loads, connects nothing until the org sign-in")}
</div>

<h2>Bidirectional proof</h2>
<div class="grid">
{figure("publish-obsbot-answer.png", "The embedded Publish panel sent <code>outside.set_config</code> {{exposure_time: 0.010}}; the OBSBOT component's answer shows below it")}
</div>
<ul>
<li>Embedded Publish panel → the deployment's recorder (client publish, A86) → the attach lease → the component's <code>set_config</code> In →
the component's reply on <code>response</code>, read back inside the viewer and by an independent second client:
<b>{html.escape(answers[0] if answers else "no answer captured")}</b></li>
<li>No setting was applied, by the devices' own rules: the OBSBOT plug-in owner's camera is read-only; the D405's stream switch was refused
with <code>BusLockHeld</code> (the rack bus lock held by the fdcanusb owner deployment). Both are interlocks, left alone.</li>
<li>Boards are read-only: record.toml names only <code>set_config</code> (A91), so the CAN bus deployment advertises no writable input.</li>
</ul>

<h2>Measured: RobotDx's page vs the embed (thresholds ≤500 ms, ≥27 fps, ≤100 ms p95, state ≥10 Hz)</h2>
<div class="scroll"><table>
<tr><th rowspan="2">Device</th><th colspan="3">RobotDx's own page (bench/streams_driver.js, the ruler)</th><th colspan="3">Embedded viewer (bench_embed.js, Lichtblick, GPU)</th></tr>
<tr><th>first picture</th><th>painted</th><th>capture→paint p95</th><th>first picture</th><th>painted</th><th>capture→paint p95</th></tr>
{"".join(rows())}
</table></div>
<ul class="muted">
<li>The ruler (<code>tests/test_acceptance_foxglove_latency.py</code> + <code>bench/streams_driver.js</code>) clicks RobotDx's own tree rows; it was run unchanged
for the left half. The embed's half is <code>prototypes/foxglove-embed/bench_embed.js</code>: the same flow and thresholds, painted frames counted by
GPU uploads per Image panel (a dark room's frames are too alike for the pixel hash), capture stamps from an independent second client of the same recorder.</li>
<li>The embed's first picture includes Lichtblick's app boot: its only API is the URL, so every device switch reloads it (3-5 s). The official embed
switches with <code>setDataSource</code> / <code>selectLayout</code> and no reload: not measured (sign-in).</li>
<li>Before the browser: the inproc recorder drains every 100 ms (<code>DataRecorder(hz=10)</code>), so a frame waits 0-100 ms before it leaves the deployment
(OBSBOT capture→receive p50 66 ms, p95 115 ms). The dora lane's D405 recorder: p50 16-24 ms.</li>
<li>The D405 and the CAN bus were moved to the dora backend by another lane during the run; the D405 embed numbers are from that recorder.</li>
</ul>

<h2>Side by side</h2>
<div class="grid">
{figure("robotdx-obsbot.png", "RobotDx's own OBSBOT page (today's main): State tab stream + field tree; Open in Foxglove (web) ▾")}
{figure("embed-obsbot.png", "The same device in the embedded viewer")}
</div>

<h2>What v2 needs</h2>
<ol>
<li><b>Zach's sign-in to the Foxglove org</b> in the browser that opens the page, and the org slug in the page's box; then the official embed replaces Lichtblick.</li>
<li><b>Custom panels on the parent-owned connection</b>: the page already owns the WebSocket (<code>window.FoxgloveTap</code>); a RobotDx panel subscribes on the same socket.</li>
<li><b>Recorder latency</b>: drain on each send, not every 100 ms (the dora lane's recorder already is ~20 ms).</li>
<li><b>Fast pictures</b>: every camera sends its own JPEG (A90); the D405 needs a compressed colour (and depth) stream; decode with WebCodecs/ImageDecoder in a worker.</li>
<li><b>Streams on when watched</b>: the lazy recorder knows a client subscribed; that should turn a camera's stream on (today RobotDx's warm watch does).</li>
<li><b>Unix stamps on board state</b>: ServoState <code>header.stamp</code> is monotonic; capture→paint for boards used the recorder's log time.</li>
<li><b>Client publish without <code>_type</code></b>: like_keras decodes a client message as codec JSON, so a Publish template must name the type.</li>
<li><b>Machine-wide defaults</b>: add <code>record = "foxglove"</code> and <code>foxglove_client_publish = ["set_config"]</code> to ~/.config/like_keras/record.toml once the
like_keras every unit runs has A91 (the bam_ws checkout lacks it; its old code refuses unknown keys). Until then the demo's units use
<code>XDG_CONFIG_HOME=~/.config/robotdx-foxglove-embed</code>.</li>
</ol>
</main></body></html>
"""
    OUT.write_text(page)
    print(OUT)


if __name__ == "__main__":
    main()
