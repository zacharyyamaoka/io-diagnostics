"""Build the "I plug in a device: how does it show up?" system diagram report (one self-contained HTML page).

Every box and arrow is read off the code on 2026-12-11 (paths and commits are in BOXES / WHERE below); the status of each
(built / in flight / planned) is what git says, not what a note says.

    /usr/bin/python3 /home/bam/io-monitor/docs/build_plug_in_diagram.py --screenshot <developer-view.png>

The screenshot is the running app's Developer view (http://127.0.0.1:8821/dx/?go=developer), captured headlessly with
Playwright; it is embedded only when under 256 KB, else left out. Output:
/home/bam/io-monitor/reports/plug-in-system-diagram-2026-12-11.html
"""

from __future__ import annotations

import argparse
import base64
import html
import textwrap
from pathlib import Path

OUT = Path("/home/bam/io-monitor/reports/plug-in-system-diagram-2026-12-11.html")
MAX_SHOT_BYTES = 256 * 1024

BUILT, FLIGHT, PLANNED = "built", "flight", "planned"
LABEL = {BUILT: "BUILT", FLIGHT: "IN FLIGHT", PLANNED: "PLANNED"}

FONT = 12
LINE = 15.5
CHAR_PX = 6.7  # WHY: a generous average width for the system sans at 12 px; the render check measures the real bboxes

# ---- the boxes: (key, x, width, repo strip, title, status, status note, body) ---------------------------------------
CHAIN = [
    ("kernel", 16, 180, "Linux (stock)", "0 · You plug it in", BUILT, "the OS",
     "The kernel binds a driver (cdc_acm for an fdcanusb), makes /dev/ttyACM0 and can0, writes sysfs, and udev "
     "announces the device."),
    ("detect", 228, 190, "io-monitor · io_facts/", "1 · Detect", BUILT, "a4b7814, Oct 22",
     "Reads sysfs, /dev and udev's database and never opens a device. usb, pci, netdev, tty, v4l make one "
     "computer → bus → device tree. udev.py listens to udevadm monitor, so a plug shows within a second. "
     "open_files.py says who holds each port."),
    ("claim", 450, 190, "io-monitor · io_facts/registry.py", "2 · Claim (which driver?)", BUILT,
     "ae11c42 + b758ff0",
     "Each driver repo declares the devices it claims (MATCHES, plus MATCH_STRINGS for the USB product name). "
     "registry_probe.py reads them inside that driver's own .venv, so io-monitor imports no driver. "
     "Result: fdcanusb → moteus, \"vid:pid + product string\"."),
    ("launch", 672, 180, "robot_drivers · PEP 0006", "3 · Launch the owner", PLANNED, "designed (b871409), no code",
     "On a claim: start that driver's owner for this device, or attach to the one already running. Named in the "
     "canfd-tree lane as udev + lk-owner@<key>.service. Today an owner is started by hand."),
    ("own", 884, 190, "driver_moteus · owner.py, layout.py", "4 · Own the device", FLIGHT,
     "80bcbd6, unmerged",
     "The ONE process that opens the adapter (a second opener steals bytes). A read-only scan finds which CAN ids "
     "answer; it builds a like_keras System: self = CanBusComponent (the adapter), can11, can12 … = ServoComponent. "
     "Serves it on like_keras/usb:0483:5740:272813EF@1-3.sock. Refuses a port someone else holds."),
    ("show", 1106, 162, "io-monitor · plugins/component_subscriber.py", "5 · Show it", FLIGHT, "d121179",
     "Attaches read-only to the socket named after the device, asks the owner to describe itself, and draws a row "
     "per component: the adapter, each board under it. No bus row. Each row's page comes from its contract. No "
     "owner → \"claimed, no owner\"; it never starts one."),
]
ROW2 = [
    ("reset", 16, 180, "io-monitor · recovery/, cli.py", "Reset a port", BUILT, "gated",
     "Per device: its own reset, then the USB port's, then a human. `act reset_port` needs --confirm, and a port "
     "another process holds needs --confirm-holders too."),
    ("log", 228, 190, "io-monitor · activity.py, eventlog.py, logview.py", "Activity log", BUILT, "on main",
     "udev events become \"plugged in\" rows within a second; the kernel log and journal confirm them; stored as "
     "JSONL, one file per boot. A \"found in the registry → driver\" event is in flight (d121179)."),
    ("dev", 450, 190, "io-monitor · io_diagnostics/developer.py", "Developer view", BUILT, "ae11c42",
     "Driver registry, devices now and how strongly each is claimed, permissions, who holds each port, and which "
     "attach socket is named after a device. Screenshot below."),
    ("lk", 672, 180, "like_keras", "The plumbing", BUILT, "7f7c62a",
     "Components, Systems, Deployments. attach.py serves a running deployment's ports on a unix socket; "
     "HELLO → DESCRIBE returns its own description (components, contracts, ports)."),
    ("comp", 884, 190, "robot_components", "Part components", BUILT, "c422bf4",
     "CanBusComponent and ServoComponent: one part on the standard ports current_state, current_config and "
     "diagnostics."),
    ("contract", 1106, 162, "robot_drivers", "Contracts → pages", BUILT, "on main",
     "Each kind of part (servo, CAN bus, camera …) has a contract and a page; a table maps each contract to "
     "its component class (in code: COMPONENT_CLASS)."),
]
DX = ("rdx", 884, 384, "robot_diagnostics", "The part that actually diagnoses", BUILT, "ab262db",
      "Health from a part's robot_msgs readings, as pure functions: a spec per reading type; inside each component, "
      "observe on every read and diagnose once a second into a DiagnosticRecord on its diagnostics port. "
      "io-monitor only shows these. Its stock_diagnostics.py also runs the offline checks over stored history.")

# ---- where the code lives ------------------------------------------------------------------------------------------
WHERE = [
    ("Detect", "/home/bam/io-monitor/io_facts/", "skeleton.py merges usb.py, pci.py, netdev.py, tty.py, v4l.py; udev.py, "
     "open_files.py, kernel_log.py, journal.py", "main"),
    ("Claim", "/home/bam/io-monitor/io_facts/registry.py, registry_probe.py", "+ each driver's MATCHES: "
     "driver_moteus/src/driver_moteus/discovery.py, driver_obsbot/…/devices.py, driver_realsense/…/discovery.py, "
     "driver_computer/…/devices.py", "main ae11c42; driver_moteus origin/main b758ff0"),
    ("Launch", "—", "PEP 0014 on lane/canfd-tree names udev + lk-owner@<key>.service; no file in any repo or in "
     "/etc/udev/rules.d", "planned"),
    ("Own", "/home/bam/driver_moteus/src/driver_moteus/owner.py, layout.py", "python -m driver_moteus.owner <serial>",
     "branch claude/layout 80bcbd6, not merged"),
    ("Show", "/home/bam/io-monitor/plugins/component_subscriber.py", "read_owner, owner_rows; plugins.d/moteus_servo.toml; "
     "io_diagnostics/host.py _driver_matched", "lane/canfd-tree d121179, not merged"),
    ("Logs", "/home/bam/io-monitor/io_diagnostics/activity.py, eventlog.py, logview.py", "", "main"),
    ("Reset", "/home/bam/io-monitor/io_diagnostics/recovery/, cli.py (act … reset_port)", "", "main"),
    ("Developer view", "/home/bam/io-monitor/io_diagnostics/developer.py", "/dx/?go=developer", "main ae11c42"),
    ("Plumbing", "/home/bam/like_keras/src/like_keras/attach.py, deployment.py", "", "7f7c62a"),
    ("Components", "/home/bam/robot_components/src/robot_components/can_bus.py, servo.py", "", "c422bf4"),
    ("Contracts", "/home/bam/robot_drivers/src/robot_drivers/component.py", "COMPONENT_CLASS", "main"),
    ("Diagnostics", "/home/bam/robot_diagnostics", "used inside components; io-monitor stock_diagnostics.py", "ab262db"),
]

DIFFERS = [
    "<b>Nothing starts the owner when you plug in.</b> The note's chain reads as automatic, but step 3 has no code in "
    "any repo (no service, no udev rule); PEP 0014 says an owner is started by hand until the plug-in chat's lane lands.",
    "<b>No bus row.</b> The P4 callout (and this task's brief) say adapter → bus → boards. The code built after it is "
    "flat, boards directly under the adapter, per Zach later that day: \"the bus doesn't really exist as a device\".",
    "<b>Steps 4 and 5 are not on main.</b> The note says layout.py is \"running\"; it, owner.py and the io-monitor side "
    "exist only on unmerged branches (driver_moteus claude/layout, io-monitor lane/canfd-tree). On main, "
    "plugins.d/moteus_servo.toml still hangs a firmware-twin CAN bus off the computer.",
    "<b>Two PEP 0014s.</b> main's 0014 is the io-monitor rename (687f33a); lane/canfd-tree's 0014 is \"the owner "
    "deployment is the device's layout\". They collide when the lane lands.",
    "<b>PEP 0013 is already stale on one line:</b> \"no driver does [MATCH_STRINGS] yet\"; driver_moteus b758ff0 does "
    "(on its origin/main; the local checkout sits on branch codex/fivebar-release-identity).",
    "<b>Two things are called RobotDx.</b> robot_diagnostics' README is titled \"robot-diagnostics (RobotDx)\" and so "
    "was this app; after the rename, the diagnostics library is the one doing diagnostics, io-monitor shows them.",
]


# ---- SVG ------------------------------------------------------------------------------------------------------------
def wrap(text: str, width: float) -> list[str]:
    return textwrap.wrap(text, max(10, int((width - 22) / CHAR_PX)), break_long_words=True, break_on_hyphens=False)


def needed_height(box: tuple, width: float | None = None) -> float:
    _, _, w, _, _, _, _, body = box
    return 74 + len(wrap(body, width or w)) * LINE + 12


def draw_box(box: tuple, y: float, h: float) -> str:
    key, x, w, repo, title, status, note, body = box
    e = html.escape
    parts = [f'<g class="box {status}" data-box="{key}">',
             f'<rect class="frame" x="{x}" y="{y}" width="{w}" height="{h}" rx="9"/>',
             f'<path class="strip" d="M{x} {y + 9}a9 9 0 0 1 9-9h{w - 18}a9 9 0 0 1 9 9v13h-{w}z"/>',
             f'<text class="repo" x="{x + 10}" y="{y + 15.5}">{e(repo if len(repo) * 6 < w - 14 else repo[: int((w - 26) / 6)] + "…")}</text>',
             f'<text class="title" x="{x + 10}" y="{y + 41}">{e(title)}</text>',
             f'<text class="pill" x="{x + 10}" y="{y + 58}"><tspan class="tag">{LABEL[status]}</tspan>'
             f'<tspan class="note" dx="6">{e(note)}</tspan></text>']
    lines = wrap(body, w)
    parts.append(f'<text class="body" x="{x + 10}" y="{y + 78}">')
    for i, line in enumerate(lines):
        parts.append(f'<tspan x="{x + 10}" dy="{0 if i == 0 else LINE}">{e(line)}</tspan>')
    parts.append("</text></g>")
    return "".join(parts)


def arrow(d: str, status: str, label: str = "", lx: float = 0, ly: float = 0, anchor: str = "middle") -> str:
    out = f'<path class="arrow {status}" d="{d}" marker-end="url(#head-{status})"/>'
    if label:
        out += f'<text class="alabel {status}" x="{lx}" y="{ly}" text-anchor="{anchor}">{html.escape(label)}</text>'
    return out


def svg() -> str:
    top = 92
    h1 = max(needed_height(b) for b in CHAIN)
    y2 = top + h1 + 74
    h2 = max(needed_height(b) for b in ROW2)
    y3 = y2 + h2 + 58
    h3 = needed_height(DX)
    height = y3 + h3 + 16
    pos = {b[0]: (b[1], top, b[2], h1) for b in CHAIN}
    pos |= {b[0]: (b[1], y2, b[2], h2) for b in ROW2}
    pos[DX[0]] = (DX[1], y3, DX[2], h3)

    def mid_y(k):
        return pos[k][1] + 41

    def right(k):
        return pos[k][0] + pos[k][2]

    def cx(k):
        return pos[k][0] + pos[k][2] / 2

    def bottom(k):
        return pos[k][1] + pos[k][3]

    a = []
    chain_status = [BUILT, BUILT, PLANNED, PLANNED, FLIGHT]
    for (left, nxt), status in zip(zip(CHAIN, CHAIN[1:]), chain_status):
        k1, k2 = left[0], nxt[0]
        a.append(arrow(f"M{right(k1) + 2} {mid_y(k1) - 5}H{pos[k2][0] - 4}", status))
    # claim -> show directly, over the top: the row exists before (and without) an owner
    a.append(arrow(f"M{cx('claim')} {top - 2}V{top - 40}H{cx('show')}V{top - 6}", FLIGHT,
                   "claim alone → a \"claimed, no owner\" row until an owner answers", (cx('claim') + cx('show')) / 2,
                   top - 47))
    # down / up links to row 2
    # WHY off-centre: the centre line would cross the "WHAT IT LEANS ON" band label (measured in the render)
    reset_x = pos['reset'][0] + pos['reset'][2] - 30
    a.append(arrow(f"M{reset_x} {y2 - 2}V{bottom('kernel') + 6}", BUILT, "resets the port", reset_x - 6, y2 - 22, "end"))
    a.append(arrow(f"M{cx('detect')} {bottom('detect') + 2}V{y2 - 6}", BUILT, "events", cx('detect') + 6, y2 - 30,
                   "start"))
    a.append(arrow(f"M{cx('claim')} {bottom('claim') + 2}V{y2 - 6}", BUILT, "claims", cx('claim') + 6, y2 - 30,
                   "start"))
    a.append(arrow(f"M{cx('lk')} {y2 - 2}L{pos['own'][0] + 30} {bottom('own') + 6}", BUILT, "System, socket",
                   cx('lk') - 6, y2 - 30, "end"))
    a.append(arrow(f"M{cx('comp')} {y2 - 2}V{bottom('own') + 6}", BUILT, "components", cx('comp') + 6, y2 - 30,
                   "start"))
    a.append(arrow(f"M{cx('contract')} {y2 - 2}V{bottom('show') + 6}", BUILT, "pages", cx('contract') + 6, y2 - 30,
                   "start"))
    a.append(arrow(f"M{cx('comp')} {y3 - 2}V{bottom('comp') + 6}", BUILT, "health on the diagnostics port",
                   cx('comp') + 6, y3 - 22, "start"))

    boxes = [draw_box(b, top, h1) for b in CHAIN] + [draw_box(b, y2, h2) for b in ROW2] + [draw_box(DX, y3, h3)]
    band = (f'<text class="band" x="16" y="{top - 64}">THE PLUG-IN CHAIN, LEFT TO RIGHT</text>'
            f'<text class="band" x="16" y="{y2 - 46}">WHAT IT LEANS ON</text>'
            f'<text class="band" x="16" y="{y3 + 14}">HEALTH</text>'
            f'<text class="bandnote" x="16" y="{y3 + 34}">robot_diagnostics runs inside</text>'
            f'<text class="bandnote" x="16" y="{y3 + 50}">the owner\'s components, not</text>'
            f'<text class="bandnote" x="16" y="{y3 + 66}">inside io-monitor.</text>')
    defs = "".join(f'<marker id="head-{s}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path class="head {s}" d="M0 0L10 5L0 10z"/></marker>'
                   for s in (BUILT, FLIGHT, PLANNED))
    return (f'<svg id="diagram" viewBox="0 0 1284 {height:.0f}" role="img" aria-labelledby="dtitle" '
            f'xmlns="http://www.w3.org/2000/svg"><title id="dtitle">Plug-in chain: kernel, detect, claim, launch, '
            f'own, show</title><defs>{defs}</defs>{band}{"".join(boxes)}{"".join(a)}</svg>')


CSS = """
:root{--bg:#f7f6f3;--card:#ffffff;--ink:#1d1d1f;--muted:#6b6b70;--line:#d9d7d2;--strip:#efede8;
--built:#2f6b45;--flight:#2457c5;--planned:#8a8a90;--tagbg-built:#e3f0e7;--tagbg-flight:#e4ebfb;--tagbg-planned:#ececee}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#17181a;--card:#202124;--ink:#ececec;
--muted:#a0a0a6;--line:#3a3b3f;--strip:#2a2b2f;--built:#6fc28d;--flight:#7ea6ff;--planned:#8d8d94;
--tagbg-built:#1f3527;--tagbg-flight:#1e2a47;--tagbg-planned:#2c2c30}}
:root[data-theme="dark"]{--bg:#17181a;--card:#202124;--ink:#ececec;--muted:#a0a0a6;--line:#3a3b3f;--strip:#2a2b2f;
--built:#6fc28d;--flight:#7ea6ff;--planned:#8d8d94;--tagbg-built:#1f3527;--tagbg-flight:#1e2a47;--tagbg-planned:#2c2c30}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Inter,sans-serif}
main{max-width:1320px;margin:0 auto;padding:28px 16px 60px}
h1{font-size:24px;line-height:1.3;margin:0 0 6px}
.sub{color:var(--muted);margin:0 0 18px;max-width:900px}
h2{font-size:17px;margin:34px 0 10px}
.legend{display:flex;flex-wrap:wrap;gap:18px;margin:0 0 12px;font-size:13.5px;color:var(--muted)}
.legend span{display:inline-flex;align-items:center;gap:8px}
.legend svg{flex:none}
.fig{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px;overflow-x:auto}
#diagram{display:block;width:100%;min-width:980px;height:auto}
#diagram .frame{fill:var(--card);stroke-width:1.6}
#diagram .strip{fill:var(--strip)}
#diagram .built .frame{stroke:var(--built)}
#diagram .flight .frame{stroke:var(--flight);stroke-dasharray:7 5}
#diagram .planned .frame{stroke:var(--planned);stroke-dasharray:2 4}
#diagram text{fill:var(--ink);font-family:system-ui,-apple-system,"Segoe UI",Inter,sans-serif}
#diagram .repo{font-size:10.5px;fill:var(--muted);font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
#diagram .title{font-size:14px;font-weight:650}
#diagram .pill{font-size:10.5px}
#diagram .tag{font-weight:700;letter-spacing:.04em}
#diagram .built .tag{fill:var(--built)} #diagram .flight .tag{fill:var(--flight)} #diagram .planned .tag{fill:var(--planned)}
#diagram .note{fill:var(--muted)}
#diagram .body{font-size:12px}
#diagram .band{font-size:11px;font-weight:700;letter-spacing:.08em;fill:var(--muted)}
#diagram .bandnote{font-size:12px;fill:var(--muted)}
#diagram .arrow{fill:none;stroke-width:2}
#diagram .arrow.built{stroke:var(--built)}
#diagram .arrow.flight{stroke:var(--flight);stroke-dasharray:7 5}
#diagram .arrow.planned{stroke:var(--planned);stroke-dasharray:2 4}
#diagram .head.built{fill:var(--built)} #diagram .head.flight{fill:var(--flight)} #diagram .head.planned{fill:var(--planned)}
#diagram .alabel{font-size:11.5px}
#diagram .alabel.built{fill:var(--built)} #diagram .alabel.flight{fill:var(--flight)} #diagram .alabel.planned{fill:var(--planned)}
ul.differs{padding-left:20px;max-width:980px} ul.differs li{margin:6px 0}
table{border-collapse:collapse;width:100%;font-size:13.5px}
td{border-top:1px solid var(--line);padding:7px 10px 7px 0;vertical-align:top}
td:first-child{font-weight:600;white-space:nowrap;width:1%}
code,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;overflow-wrap:anywhere}
td.st{color:var(--muted);white-space:nowrap}
.where{overflow-x:auto}
figure.shot{margin:0}
figure.shot img{display:block;max-width:100%;height:auto;border:1px solid var(--line);border-radius:10px}
figcaption{color:var(--muted);font-size:13px;margin-top:6px}
footer{color:var(--muted);font-size:12.5px;margin-top:36px}
@media (max-width:700px){h1{font-size:20px} td.st{white-space:normal}}
"""


def legend_swatch(status: str) -> str:
    dash = {BUILT: "", FLIGHT: ' stroke-dasharray="7 5"', PLANNED: ' stroke-dasharray="2 4"'}[status]
    return (f'<span><svg width="44" height="12" aria-hidden="true"><line x1="2" y1="6" x2="42" y2="6" '
            f'stroke="var(--{status})" stroke-width="2.4"{dash}/></svg><b style="color:var(--{status})">'
            f'{LABEL[status]}</b></span>')


def page(shot: Path | None) -> str:
    rows = "".join(f"<tr><td>{html.escape(what)}</td><td><code>{html.escape(path)}</code>"
                   f"{('<br><span class=sub2>' + html.escape(extra) + '</span>') if extra else ''}</td>"
                   f'<td class="st">{html.escape(status)}</td></tr>' for what, path, extra, status in WHERE)
    shot_html = ""
    if shot is not None and shot.exists() and shot.stat().st_size < MAX_SHOT_BYTES:
        data = base64.b64encode(shot.read_bytes()).decode()
        shot_html = (f'<h2>The Developer view, running now</h2><figure class="shot"><img alt="io-monitor Developer view: '
                     f'driver registry (computer, moteus, obsbot, realsense) and devices now, one fdcanusb amber: claimed by '
                     f'moteus, no owner" src="data:image/png;base64,{data}"><figcaption>Captured headlessly from the '
                     f'preview at http://127.0.0.1:8821/dx/?go=developer (main 687f33a) on 2026-12-11. The amber fdcanusb '
                     f'on port 1-3 is step 3 missing: claimed by moteus, but no owner process is running for it.'
                     f'</figcaption></figure>')
    legend = "".join(legend_swatch(s) for s in (BUILT, FLIGHT, PLANNED))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Plug-in System Diagram</title><style>{CSS}</style></head><body><main>
<h1>Plug in a device today and io-monitor detects it and names its driver within a second; the boards behind it only
appear once an owner process runs, and nothing starts that owner yet.</h1>
<p class="sub">io-monitor (formerly io-diagnostics / RobotDx). Steps 0–2 are on main. Steps 4–5 (owner → rows per board)
are written but sit on two unmerged branches. Step 3, the launcher that turns "claimed" into "owned", is only a name in a
PEP. Health itself comes from robot_diagnostics, running inside each part's component.</p>
<div class="legend">{legend}<span>box = one piece of code · grey strip = where it lives</span></div>
<div class="fig">{svg()}</div>
<h2>Not as the daily note says</h2>
<ul class="differs">{''.join(f'<li>{item}</li>' for item in DIFFERS)}</ul>
<h2>Where the code lives</h2>
<div class="where"><table>{rows}</table></div>
{shot_html}
<footer>Built by <span class="mono">/home/bam/io-monitor/docs/build_plug_in_diagram.py</span> on 2026-12-11 from
io-monitor main 687f33a, lane/canfd-tree d121179; driver_moteus origin/main b758ff0, claude/layout 80bcbd6.</footer>
</main></body></html>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshot", type=Path, help="PNG of the Developer view (embedded only if < 256 KB)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page(args.screenshot), encoding="utf-8")
    print(f"{args.out} {args.out.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
