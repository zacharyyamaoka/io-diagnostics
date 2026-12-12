"""Builds the board-uuid-check report (lane uuid-check, 2026-12-11): screenshots + measured numbers from tests/test_board_uuid_check_pages.js.

    IO_DIAG_SHOTS=<dir> node tests/test_board_uuid_check_pages.js
    python3 docs/build_uuid_check_report.py <shots dir> <out.html> [--counts "branch pytest|main pytest"]

Self-contained (screenshots as JPEG data URIs); WHY it goes to reports/media/: the inlined shots are over 256 KB.
"""

import base64
import html
import io
import json
import sys
from pathlib import Path

from PIL import Image

shots, out = Path(sys.argv[1]), Path(sys.argv[2])
counts = sys.argv[sys.argv.index("--counts") + 1] if "--counts" in sys.argv else ""
measured = json.loads((shots / "measured-uuid-check.json").read_text())


def jpeg(name: str) -> str:
    buffer = io.BytesIO()
    Image.open(shots / name).convert("RGB").save(buffer, "JPEG", quality=78)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def figure(name: str, caption: str) -> str:
    return f'<figure><img src="{jpeg(name)}" alt="{html.escape(caption)}"><figcaption>{caption}</figcaption></figure>'


rows = "".join(
    f"<tr><td>{html.escape(m['what'])}</td><td>{m.get('x')}, {m.get('y')}</td><td>{m.get('w')} x {m.get('h')}</td>"
    f"<td>{'yes' if m.get('visible') else 'NO'}</td><td>{'yes' if m.get('onTop') else 'NO'}</td><td>{'ok' if m['ok'] else 'FAIL'}</td></tr>"
    for m in measured
)
page = f"""<!doctype html><meta charset="utf-8"><title>Board uuid check in RobotDx</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1180px;margin:2rem auto;padding:0 1rem;color:#1b1f24}}
figure{{margin:1.2rem 0}}img{{width:100%;border:1px solid #d0d7de;border-radius:6px}}figcaption{{font-size:13px;color:#57606a}}
table{{border-collapse:collapse;font-size:13px}}td,th{{border:1px solid #d0d7de;padding:3px 8px;text-align:left}}code{{background:#f3f4f6;padding:1px 4px;border-radius:3px}}</style>
<h1>A board with the wrong uuid is flagged in RobotDx, and gets none of the folder's rows</h1>
<p><b>Proven in the real page, on a replay of driver_moteus 691f0f6 (no hardware).</b> RobotDx already renders the new status correctly:
no page change was needed. Branch <code>lane/uuid-check</code>, not merged.</p>
<ul>
<li><b>CAN 15 (folder: w2, pins d28a8925) answers the rack's wrist_pendulum uuid 3d5b7053&hellip;</b> &rarr; WARN <code>BoardUuidMismatch</code>,
 message "uuid 3d5b7053&hellip; doesn't match the folder's d28a8925 for w2: wrong board or a stale record" in its header and its Diagnostics tab;
 the tree gives it no motor or joint row.</li>
<li><b>CAN 14 (folder: w1) with an unreadable uuid</b> &rarr; UNKNOWN <code>BoardUuidUnread</code> "uuid unread: cannot confirm it is w1"; its motor and w1 rows stay.
 (Its separate <code>id</code> check is unknown too, for the same missing registers.)</li>
<li><b>The other five boards</b> answer the uuid their folder pins: no uuid status, four ok rows, motor and joint rows as before.</li></ul>
{figure('can15-wrong-uuid-diagnostics.png', 'CAN 15, the mismatched board: WARN in the header and tab, the uuid row opened (message + code), no children in the tree.')}
{figure('can14-unread-uuid-diagnostics.png', 'CAN 14, uuid unread: UNKNOWN, the row opened; the motor and w1 rows are listed under it and in the tree.')}
{figure('can13-correct-uuid-diagnostics.png', 'CAN 13, a correct board: ok, four rows, no uuid row.')}
{figure('tree-uuid-check.png', 'The tree: CAN 15 alone, every other board with its motor and joint.')}
<h2>Where the data comes from</h2>
<p>Fixture <code>tests/fixtures/plugins-fivebar-uuid</code>: driver_moteus 691f0f6's <code>diagnose</code> on its fake bus, options parsed from the shipped
<code>plugins.d/moteus_servo.toml</code>, hardware folder = the pinned bam_fb_v2@20202ff94 with its bus moved to F1's fdcanusb 272813EF.
The shipped config also pins the rack's two folders, which name the same adapter and CAN 11-15, so they are left out (beside them CAN 15 could not say
which unit it is). Replayed, never run: <b>fixture, not real</b>, on every tab. Real-device proof is a separate step outside the sandbox.</p>
<h2>Tests</h2><p>{html.escape(counts) or 'see the handoff'}</p>
<h2>Measured elements (1400 x 900 viewport)</h2>
<table><tr><th>element</th><th>x, y</th><th>w x h</th><th>visible</th><th>on top</th><th></th></tr>{rows}</table>
<h2>Left alone</h2><ul><li>The Diagnostics row opens to message, code and timing; a status's <code>values</code> (full uuid, folder prefix, joint) are not drawn on this page for any check, so they are asserted through the API. The message already carries both prefixes and the joint.</li>
<li>The rack's folders were not re-pinned or mixed into this fixture (the one-DOF lane's ground).</li></ul>
"""
out.write_text(page)
print(out, len(page))
