"""Build reports/media/open-in-menu-2026-12-12.html: the "Open in ▾" menu (PEP 0026), proved on real devices.

    python3 /home/bam/bam_ws/src/core/io-monitor/docs/build_open_in_menu_report.py
"""

from __future__ import annotations

import base64
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "reports" / "media" / "open-in-menu-2026-12-12"
OUT = ROOT / "reports" / "media" / "open-in-menu-2026-12-12.html"


def img(name: str, alt: str) -> str:
    path = MEDIA / name
    kind = "png" if name.endswith(".png") else "jpeg"
    data = base64.b64encode(path.read_bytes()).decode()
    return f'<figure><img src="data:image/{kind};base64,{data}" alt="{alt}"><figcaption>{alt}</figcaption></figure>'


HTML = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Open in menu</title><style>
:root{{--bg:#fff;--fg:#1b1d21;--mut:#5d6470;--line:#dde1e6;--ok:#2e9d5b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#15171a;--fg:#e6e8eb;--mut:#9aa3ad;--line:#2c3036}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:0 auto;padding:24px 16px}}
h1{{font-size:24px;margin:0 0 6px}} h2{{font-size:18px;margin:28px 0 8px;border-top:1px solid var(--line);padding-top:16px}}
.verdict{{font-size:16px}} figure{{margin:12px 0}} img{{max-width:100%;border:1px solid var(--line);border-radius:6px}}
figcaption{{color:var(--mut);font-size:13px}} code{{font-size:13px}} li{{margin:3px 0}} .mut{{color:var(--mut)}}
</style></head><body>
<h1>Open in ▾ — one button, four viewers, on every RobotDx page</h1>
<p class="verdict"><b>Every entity in RobotDx now has one "Open in ▾" split button: Foxglove (local) by default, then Foxglove (web),
Rerun (local), Rerun (web).</b> Each target is enabled only when it can work and otherwise says why. Proved on the real EMEET webcam
(all four enabled) and the OBSBOT (Foxglove-only recorder: Rerun rows disabled with the reason). io-monitor <code>origin/main</code> @
<code>4656f13</code>; your Preview (8821) serves it.</p>

<h2>The menu on a real device</h2>
{img("preview-emeet-menu-open.jpg", "Preview, EMEET PIXY webcam (restarted with --record rerun,foxglove): all four targets live, Foxglove (local) is the default; each row says which layout or Rerun tab is this component's")}
{img("obsbot-foxglove-only.jpg", "OBSBOT runs a Foxglove-only recorder: the menu knows — Foxglove rows enabled, Rerun rows disabled with 'Its data recorder has no Rerun backend'")}
{img("live-d405-menu-open.png", "D405 runs without a recorder: every row stays visible, disabled, and the bar shows the one command that fixes it")}

<h2>How it decides</h2>
<ul>
<li><b>What the recorder streams</b>: the component's like_keras deployment datasheet (A87 <code>recorder</code> section) says which backends run.</li>
<li><b>What this computer has</b>: <code>GET /api/v1/viewers</code> finds the Foxglove app (.deb, PATH, snap, /opt) and the native Rerun viewer.</li>
<li><b>Default</b>: your last pick (remembered in the browser), else the first that works of Foxglove local → web → Rerun local → web.</li>
<li><b>Local</b> targets are opened by the RobotDx host (<code>POST /api/v1/viewers/open</code>): <code>foxglove-studio "foxglove://open?ds=foxglove-websocket&amp;ds.url=…"</code>, or <code>rerun --connect …</code>. It never starts or stops a deployment.</li>
</ul>

<h2>Foxglove desktop: the deep link, verified</h2>
{img("foxglove-desktop-deeplink-2026-12-12.png", "Your Foxglove desktop app (an isolated copy on a private display), opened by the deep link: signed in to BAM Robotics, connected to a like_keras recorder, every component topic listed")}
<p class="mut">Still showing your last layout ("Aqua Hawk"), which is the next point.</p>

<h2>Layouts without the manual import</h2>
<p>Foxglove links accept <code>layoutId</code> of a layout saved in your org. robot_component_viz <code>8127186</code> adds
<code>python -m robot_component_viz.foxglove_publish &lt;layouts dir&gt; --prefix &lt;deployment&gt;</code>: it upserts each component's layout as a
BAM team layout (folder <code>robot_component_viz</code>) and records its id; the menu then appends <code>layoutId</code> so Foxglove opens straight on
the component's tabs. It needs an org API key (scopes layouts.create / list / update) in <code>~/.config/foxglove/api_key</code> — yours to make.</p>

<h2>Decided for you</h2>
<ul>
<li>Restarted the EMEET webcam deployment with <code>--record rerun,foxglove</code> so one real device has every option. Undo: <code>lk stop usb:328f:00c0:A260306000500384 &amp;&amp; lk start usb:328f:00c0:A260306000500384</code>.</li>
<li>Moved the io-monitor main checkout to <code>origin/main</code> (its one local commit was a duplicate; the peer's <code>uv.lock</code> edit kept, also saved as a patch). Undo: tag <code>archive/main-before-open-in-2026-12-12</code>.</li>
<li>Decision record: <code>docs/peps/0026-one-open-in-menu-per-entity-foxglove-local.md</code>.</li>
</ul>

<h2>Not proved</h2>
<ul>
<li>Foxglove <b>web</b> while signed in: Claude in Chrome was disconnected and the app's browser pane is not signed in. The link keeps its target through Foxglove's sign-in redirect.</li>
<li><code>layoutId</code> end to end: needs the API key.</li>
<li>Real Foxglove / Rerun apps launched from the button: tests used stub apps; the deep link itself was run against the real app.</li>
</ul>
</body></html>
"""

OUT.write_text(HTML, encoding="utf-8")
print(OUT)
