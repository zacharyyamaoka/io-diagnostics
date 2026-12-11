"""Builds the fixed-tabs report (docs/peps/0017): every part's page shows the same five tabs. Before (PEP 0005's per-section tabs)
and after, for the Computer, a NIC, a SERVO page, a camera and a real five-bar moteus-c1 with its Command console, from:

- a shoot directory per side (`<dir>/<part>-<tab>.png` + `measured.json` with each part's tab bar text and box), written by a
  small Playwright script against the contract-pages fixture (tests/fixtures/plugins-contract-pages);
- the screenshots tests/test_fivebar_parts_pages.js writes with IO_DIAG_SHOTS (c1-can14-settings / -utilities / -command: the
  last one is the Command Panel page itself after this change, the Command tab before).

Stills only, JPEG data URIs, kept under 256 KB so the page lives (and is committed) in the main checkout's reports/.

    uv run --project /home/bam/io-diagnostics python /home/bam/io-diagnostics/docs/build_fixed_tabs_report.py --before <dir> --after <dir> --before-fivebar <dir> --after-fivebar <dir> --launch <dir> --tests <txt> --out <html>
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
from pathlib import Path

from PIL import Image

PARTS = [
    ("camera", "RealSense D405 (CAMERA_RGBD page)", "Stream, Frame → State · Settings → Configuration · Gimbal (Custom, no plugin) → nothing"),
    ("nic", "Network interface enp6s0 (NETWORK_INTERFACE page)", "Network interface → State · Settings → Configuration"),
    ("servo", "SERVO fixture board CAN 11 (SERVO page)", "State → State · Settings → Configuration · Command (command form) → Utilities"),
    ("computer", "The Computer bam-GPU (COMPUTE page + driver tab)", "Overview, Clock, Filesystems → State, then the driver's Processes · Settings → Configuration"),
]
# what each AFTER still shows, per part: (file stem, caption)
AFTER_PANELS = {
    "camera": [("camera-state", "State: the Stream and Frame sections as headed blocks, a jump list on top"),
               ("camera-config", "Configuration: the contract's Settings form above the part's own configuration rows")],
    "nic": [("nic-state", "State: the Network interface section as one block")],
    "servo": [("servo-utilities", "Utilities: an \"Open Command Panel\" row (makes hardware move); the command form is not on this page")],
    "computer": [("computer-state", "State: Overview, Clock, Filesystems, Processes stacked, one poll a second for every plot")],
}


def jpeg(image: Image.Image, width: int, quality: int) -> str:
    image = image.convert("RGB")
    if image.width > width:
        image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def tab_strip(path: Path, bar: dict) -> str:
    """The header's last line and the tab bar, cropped from the right pane: the thing being compared."""
    image = Image.open(path)
    top = max(0, int(bar["y"]) - 8)
    # WHY 760 px and no downscale: the tab titles must stay readable; the widest bar (the Computer's nine tabs) ends before 760
    return jpeg(image.crop((int(bar["x"]), top, int(bar["x"]) + 760, int(bar["y"] + bar["h"] + 6))), 760, 70)


def pane(path: Path, width: int = 720) -> str:
    image = Image.open(path)
    return jpeg(image.crop((325, 60, image.width, image.height - 30)), width, 40)


def tabs_text(entry: dict) -> str:
    return " · ".join(tab["text"] for tab in entry["tabs"])


def build(before: Path, after: Path, before_fb: Path, after_fb: Path, launch: Path, tests: str) -> str:
    b = json.loads((before / "measured.json").read_text())["parts"]
    a = json.loads((after / "measured.json").read_text())["parts"]
    esc = html.escape
    rows = []
    for name, title, where in PARTS:
        five = [t["id"] for t in a[name]["tabs"]] == ["diagnostics", "state", "config", "log", "utilities"]
        panels = "".join(f'<figure><img src="{pane(after / f"{stem}.png")}" alt="{esc(caption)}"><figcaption>{esc(caption)}</figcaption></figure>'
                         for stem, caption in AFTER_PANELS[name])
        blocks = "; ".join(f"{tab}: {', '.join(names)}" for tab, names in a[name]["blocks"].items() if names)
        rows.append(f"""
<section class="part" id="{name}">
  <h2>{esc(title)}</h2>
  <p class="where">{esc(where)}</p>
  <div class="pair">
    <figure><div class="tag before">Before · {len(b[name]["tabs"])} tabs</div><img src="{tab_strip(before / f"{name}-diagnostics.png", b[name]["bar"])}" alt="before">
      <figcaption class="mono">{esc(tabs_text(b[name]))}</figcaption></figure>
    <figure><div class="tag after">After · {len(a[name]["tabs"])} tabs {"✓" if five else "✗"}</div><img src="{tab_strip(after / f"{name}-diagnostics.png", a[name]["bar"])}" alt="after">
      <figcaption class="mono">{esc(tabs_text(a[name]))}</figcaption></figure>
  </div>
  <p class="blocks">Measured blocks (the <code>.d6-blk-h</code> headings in each tab): {esc(blocks)}</p>
  <div class="panels">{panels}</div>
</section>""")
    fivebar = f"""
<section class="part" id="c1">
  <h2>A real five-bar moteus-c1 (CAN 14), with its Command console</h2>
  <p class="where">plugins-fivebar: driver_moteus' plugin replayed on the bam_fb_v2 hardware folder; the console runs on the firmware twin.
  Before, Command was a 7th tab inside the page; after, Utilities lists "Open Command Panel", which opens the same console on a page of
  its own (<code>web/command/?path=…</code>, a new browser tab). The entity page never holds a console session.</p>
  <div class="pair">
    <figure><div class="tag before">Before · the Command tab, inside the page</div><img src="{pane(before_fb / "c1-can14-command.png", 560)}" alt="before"></figure>
    <figure><div class="tag after">After · Utilities: the launcher row</div><img src="{pane(after_fb / "c1-can14-utilities.png", 560)}" alt="after"></figure>
  </div>
  <div class="pair">
    <figure><div class="tag after">After · the Command Panel it opens (own tab), console live on the twin</div><img src="{jpeg(Image.open(after_fb / "c1-can14-command.png"), 560, 40)}" alt="after"></figure>
    <figure><div class="tag after">After · the SERVO fixture's Command Panel: its command form</div><img src="{jpeg(Image.open(launch / "servo-command-panel.png"), 560, 40)}" alt="after"></figure>
  </div>
  <div class="pair">
    <figure><div class="tag before">Before · Settings tab beside Configuration</div><img src="{pane(before_fb / "c1-can14-settings.png", 560)}" alt="before"></figure>
    <figure><div class="tag after">After · Configuration › Settings block</div><img src="{pane(after_fb / "c1-can14-settings.png", 560)}" alt="after"></figure>
  </div>
</section>"""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fixed tabs</title>
<style>
:root {{ --bg: #fbfbfa; --fg: #1d1d1f; --muted: #6b6b70; --line: #e3e3e0; --card: #fff; --ok: #1f7a3a; --bad: #a33; --accent: #2f5fd0; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg: #161617; --fg: #ececec; --muted: #9a9aa0; --line: #333; --card: #1f1f21; --ok: #5fc27a; --bad: #e07070; --accent: #7fa2ff; }} }}
:root[data-theme="dark"] {{ --bg: #161617; --fg: #ececec; --muted: #9a9aa0; --line: #333; --card: #1f1f21; --ok: #5fc27a; --bad: #e07070; --accent: #7fa2ff; }}
body {{ margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.5 system-ui, sans-serif; }}
main {{ max-width: 1240px; margin: 0 auto; padding: 24px 16px 64px; }}
h1 {{ font-size: 24px; margin: 0 0 6px; }} h2 {{ font-size: 18px; margin: 0 0 4px; }}
.lead {{ font-size: 16px; }} .muted, .where, .blocks {{ color: var(--muted); font-size: 13.5px; }}
.mono, code {{ font: 12.5px ui-monospace, monospace; }}
.part {{ background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 16px; margin: 18px 0; }}
.pair {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
.panels {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 10px; }}
figure {{ margin: 0; min-width: 0; }} img {{ width: 100%; border: 1px solid var(--line); border-radius: 6px; display: block; }}
figcaption {{ font-size: 12.5px; color: var(--muted); margin-top: 4px; overflow-wrap: anywhere; }}
.tag {{ font-size: 12px; font-weight: 600; margin-bottom: 4px; }} .tag.before {{ color: var(--bad); }} .tag.after {{ color: var(--ok); }}
ul {{ padding-left: 20px; }} li {{ margin: 3px 0; }}
pre {{ background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 10px; overflow-x: auto; font: 12px ui-monospace, monospace; }}
@media (max-width: 760px) {{ .pair, .panels {{ grid-template-columns: 1fr; }} }}
</style></head><body><main>
<h1>Every part's page shows the same five tabs</h1>
<p class="lead"><b>Diagnostics · State · Configuration · Log · Utilities</b>, in that order, on every entity, measured on every entity of four
fixtures. A contract page's Sections and a driver's own tabs (Processes) are now headed blocks inside them; the command surface opens on its own page.
Rendering only: no contract, robot_models or driver changed. Decision record: <code>docs/peps/0017-every-part-s-page-shows-the-same-five.md</code>
(supersedes PEP 0005's tab rule only).</p>
<ul>
<li><b>Where a Section goes</b>: settings forms only → Configuration (above its rows) · command forms only → the Command Panel · anything else → State, stacked, with a jump list from two blocks on.</li>
<li><b>Command surface</b>: never inline. Utilities lists <b>Open Command Panel</b> (with its danger class) only where the part has a console or a command form; it opens <code>web/command/?path=…</code> in its own tab, reusing the Command console and the contract renderer. Zach: "helps keep robotdx even more light weight which is ideal!"</li>
<li><b>Live</b>: while State shows, one <code>/api/v1/reading</code> a second carries the plotted fields of <i>all</i> its blocks (one request either way); panels are patched one by one so a stream's picture is not reconnected every second.</li>
<li><b>Old links</b>: <code>?page=page-2</code>, a remembered <code>processes</code> → State.</li>
</ul>
<p class="muted">Prior art: Home Assistant's device page keeps one fixed layout whatever the integration (what we did); Windows Device Manager
changes its property-sheet tabs per device class (what PEP 0005 had).</p>
{"".join(rows)}
{fivebar}
<section class="part" id="tests"><h2>Tests</h2><pre>{esc(tests)}</pre></section>
</main></body></html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--before-fivebar", type=Path, required=True)
    parser.add_argument("--after-fivebar", type=Path, required=True)
    parser.add_argument("--launch", type=Path, required=True, help="tests/test_fixed_tabs.js's IO_DIAG_SHOTS (servo-command-panel.png)")
    parser.add_argument("--tests", type=Path, help="a text file with the test results to quote")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    tests = args.tests.read_text() if args.tests else ""
    page = build(args.before, args.after, args.before_fivebar, args.after_fivebar, args.launch, tests)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page)
    print(f"{args.out} {len(page.encode()) / 1024:.0f} KiB")


if __name__ == "__main__":
    main()
