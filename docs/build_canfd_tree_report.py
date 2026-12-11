"""Build the "plug in an fdcanusb" report (2026-12-11): the computer-row fix, the five proposals, and the owner-is-the-layout tree,
from the real app's screenshots on fdcanusb 272813EF.

    python3 docs/build_canfd_tree_report.py   # writes /home/bam/io-monitor/reports/media/canfd-tree-2026-12-11.html
"""

from __future__ import annotations

import base64
import html
from pathlib import Path

MEDIA = Path("/home/bam/io-monitor/reports/media/canfd-tree-2026-12-11")
OUT = Path("/home/bam/io-monitor/reports/media/canfd-tree-2026-12-11.html")


def img(name: str, alt: str) -> str:
    path = MEDIA / name
    kind = "png" if path.suffix == ".png" else "jpeg"
    data = base64.b64encode(path.read_bytes()).decode()
    return f'<img src="data:image/{kind};base64,{data}" alt="{html.escape(alt)}">'


PROPOSALS = [
    ("1", "Driver function <code>layout(serial)</code>, RobotDx calls it", "fails the gate: RobotDx's plugin opens the port and scans: the “direct stuff”", "lost"),
    ("2", "Parallel registry file of children", "second source of truth; cannot show a board nobody listed", "lost"),
    ("3", "Static template beside the driver's matches, ids from a bus port", "two descriptions of one thing, bound to drift", "close"),
    ("4", "The owner deployment IS the layout", "passes the gate; answering boards appear, undeclared ones too; one opener; no RobotDx code per driver", "picked"),
    ("5", "Sniff the kernel's SocketCAN <code>can0</code>", "not like_keras; only sees chattering boards; kept as a possible owner transport", "lost"),
]

ROWS = [
    ("Computer row renamed “fdcanusb · 0607623A”", "io-monitor <code>420b6ab</code>",
     "a 11-15 remembered row filed under the host's blank hardware id came back onto the computer; restore + merge now refuse another device's row"),
    ("Registry gives the adapter its driver", "io-monitor <code>afaf5df</code>, <code>e2f2fba</code>",
     "Activity: <i>fdcanusb: found in the driver registry (usb:1209:2323 + manufacturer 'mjbots' + product 'fdcanusb') → driver moteus_servo</i>; matches read from driver_moteus' own <code>robot-driver.toml</code>"),
    ("RobotDx only attaches to the device's like_keras owner", "io-monitor <code>afaf5df</code> (PEP 0016)",
     "socket <code>$XDG_RUNTIME_DIR/like_keras/usb:1209:2323:272813EF[@1-3].sock</code>; none → “claimed by moteus_servo; no owner” + the command"),
    ("The driver's owner: adapter + every board that answers", "driver_moteus <code>198c78b</code>, <code>6db417a</code>",
     "read-only scan, ONE opener, a held port (the belt's 12038DC8) is never opened; boards ~97 Hz, adapter status 2 Hz"),
    ("No bus row; boards directly under the adapter", "both",
     "“the bus doesn't really exist as a device”: the CAN-FD status is the adapter's own <b>Bus</b> tab"),
    ("Ghost rows of the retired driver's layout", "io-monitor <code>fd245c2</code>",
     "an owner's description is the whole layout: remembered children are not restored for an owner plugin"),
]

CSS = """
:root{--bg:#fff;--fg:#1d1d1f;--muted:#666;--line:#ddd;--card:#f6f6f7;--ok:#1a7f37;--warn:#9a6700;--accent:#0969da}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--fg:#e8e8ea;--muted:#9a9aa0;--line:#333;--card:#1d1d21;--ok:#3fb950;--warn:#d29922;--accent:#58a6ff}}
body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0 auto;max-width:1100px;padding:24px 16px}
h1{font-size:24px;margin:0 0 6px}h2{font-size:18px;margin:32px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
.verdict{background:var(--card);border-left:4px solid var(--ok);padding:12px 16px;border-radius:6px}
img{max-width:100%;border:1px solid var(--line);border-radius:6px;display:block;margin:8px 0}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
.picked{color:var(--ok);font-weight:600}.lost{color:var(--muted)}.close{color:var(--warn)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media (max-width:800px){.grid{grid-template-columns:1fr}}
.dim{color:var(--muted);font-size:13px}code{font-size:13px}pre{background:var(--card);padding:10px;border-radius:6px;overflow-x:auto}
"""


def main() -> None:
    proposals = "".join(f'<tr class="{cls}"><td>P{n}</td><td>{what}</td><td>{why}</td><td>{cls}</td></tr>' for n, what, why, cls in PROPOSALS)
    rows = "".join(f"<tr><td>{what}</td><td>{where}</td><td>{how}</td></tr>" for what, where, how in ROWS)
    page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CAN-FD Plug-In Tree</title><style>{CSS}</style></head><body>
<h1>Plug in an fdcanusb → its driver → its boards, each with a page</h1>
<p class="dim">2026-12-11 · io-monitor (RobotDx) main @ fd245c2 · driver_moteus origin/main @ 6db417a · verified in the real app on fdcanusb 272813EF</p>
<div class="verdict"><b>Done and live on your hardware.</b> The adapter you plugged in is found in the driver registry, RobotDx attaches to the
like_keras process that owns it, and CAN 1, 11–15 hang directly under the adapter, each with its own SERVO page filled from the real
board. Update 15:55: through the launcher (<code>robot-drivers launch usb:1209:2323:272813EF</code>, driver_moteus 4938bcd deployed) every board settles
to <b>ok</b> after ~15 s of start-up at load ~19 (99.7 Hz, gaps ≤ 20 ms); a skipped tick still shows now and then under that load.
Owners start on plug-in once the launcher chat's udev rule is installed; until then, the one launch command.</div>

<h2>Before → after</h2>
<div class="grid"><div><p class="dim">Before (your screenshot): the computer row read “fdcanusb · 0607623A”, so every computer part looked like it hung under the CAN adapter.</p>{img("before.png", "before")}</div>
<div><p class="dim">After: the computer is bam-GPU; the fdcanusb row holds CAN 1, 11–15. Owner attached, 7 components.</p>{img("adapter.jpg", "adapter row")}</div></div>

<h2>Each row is its own page</h2>
<div class="grid"><div><p class="dim">The adapter's <b>Bus</b> tab: the CAN-FD status (active, 1 / 5 Mbit/s, adapter USB 1209:2323 · 272813EF · port 1-3). No separate bus row.</p>{img("bus.jpg", "bus tab")}</div>
<div><p class="dim">CAN 11's <b>State</b> tab, read from the real board through its ServoComponent: position 15.2°, 23.5 V, 19 °C.</p>{img("board.jpg", "board page")}</div></div>

<h2>The five proposals (your question: does the driver emit it, or a parallel registry?)</h2>
<p>Criteria: gate = everything through like_keras; 40 % real devices that answer (an undeclared one too); 25 % one opener per device; 20 % no RobotDx code per driver; 15 % smallest new piece.</p>
<table><tr><th></th><th>Proposal</th><th>Why</th><th></th></tr>{proposals}</table>

<h2>What changed, where</h2>
<table><tr><th>What</th><th>Commit</th><th>How</th></tr>{rows}</table>

<h2>Proof</h2>
<ul>
<li>io-monitor <code>tests/test_component_plugin.py</code>: the plug-in story on a fake machine with a stand-in owner (driver matched, boards under the adapter, pages fill, no owner → claimed + nothing started, ST VCP on 0483:5740 refused). Mutation-checked: switching the owner branch, the match event, or the ghost guard off turns them red.</li>
<li>driver_moteus <code>tests/test_layout.py</code> (13), <code>tests/test_owner.py</code> (12): held port opens nothing, one opener, adapter on its own thread.</li>
<li>Live, 272813EF: boards 1, 11–15 answer; per board 97.4 Hz (seq 976→1463 in 5 s), max gap 17.8–19.9 ms; adapter 2 Hz, diagnostics ok; a second owner is refused (exit 2).</li>
<li>Pre-existing failures not touched (also red on main): test_host_api ×2, test_integration ×3, live io_facts, numpy-less diagnostics ×3, test_v6_converged, test_host_setup rig counts, test_default_diagnostics, test_host_plugins path name.</li>
</ul>

<h2>Decided for you (each undoable)</h2>
<ul>
<li>P4, the owner is the layout · undo: revert io-monitor afaf5df..fd245c2.</li>
<li>Attach-only RobotDx (the plug-in chat's ask, your “robot DX basically should just attach”) · the hand command until the unit lands.</li>
<li>Owner lives in <code>driver_moteus_owner</code>, not <code>driver_moteus.owner</code> (driver_moteus PEP 0005: like_keras sits above the driver) · undo: revert 198c78b.</li>
<li>Boards at 100 Hz, adapter status 2 Hz · constants at the top of driver_moteus_owner.</li>
<li>No Command console on the real declaration (its real backend has never run on hardware); RobotDx writes nothing to real boards.</li>
</ul>

<h2>Left</h2>
<ul>
<li>Fixed 15:48 (driver_moteus 4938bcd): the adapter's console line held the shared adapter 5.7 ms twice a second, pushing six board reads past the 10 ms tick (“2 ticks skipped”); it now ends at its one answer line. Occasional skips remain at load ~20 (5 of 20 one-second reports).</li>
<li>Owners on plug-in: the launcher (robot_drivers 0c39be1, <code>lk-owner@</code>) runs <code>driver_moteus_owner.launch:deployment</code> from the deployed pin — verified end to end; the udev rule is the launcher chat's to install. Slim driver_moteus_owner's own CLI once driver_moteus' like_keras pin reaches 9e4b772.</li>
<li>The belt's adapter 12038DC8 stays “claimed, no owner”: its dora node owns the port; its boards appear once that node serves the owner socket.</li>
</ul>
<p class="dim">Decision records: io-monitor docs/peps/0016-the-owner-deployment-is-the-device-s-layout.md · driver_moteus docs/peps/0005-the-fdcanusb-owner-deployment-lives-in-driver-moteus.md · built by docs/build_canfd_tree_report.py</p>
</body></html>"""
    OUT.write_text(page)
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
