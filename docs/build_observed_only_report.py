"""The report of "only what is plugged in" (2026-12-11, PEP 0021): one self-contained HTML page built from its evidence folder.

    /usr/bin/python3 /home/bam/io-monitor/docs/build_observed_only_report.py <evidence folder> /home/bam/bam_ws/src/core/io-monitor/reports/connected-only-2026-12-11.html

Reads before.png / after.png / after-expected-on.png / view-options.png (headless Chrome against the real host on bam-GPU),
state-before-rows.json / state-after-rows.json (GET /api/v1/state of origin/main and of this change, same minute), lsusb.txt,
by-id.txt and tests.txt (the suite lines). Pillow crops the tree pane and writes JPEGs so the page stays small.
"""

import base64
import html
import io
import json
import os
import sys

from PIL import Image

FOLDER, OUT = sys.argv[1], sys.argv[2]
SHA = os.environ.get("REPORT_SHA", "(unlanded)")


def jpeg(name: str, box=None, width=None) -> str:
    picture = Image.open(os.path.join(FOLDER, name)).convert("RGB")
    if box:
        picture = picture.crop(box)
    if width and picture.width > width:
        picture = picture.resize((width, round(picture.height * width / picture.width)), Image.LANCZOS)
    buffer = io.BytesIO()
    picture.save(buffer, "JPEG", quality=78)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def read(name: str) -> str:
    with open(os.path.join(FOLDER, name), encoding="utf-8") as handle:
        return handle.read()


def rows(name: str) -> dict:
    return json.loads(read(name))


TREE = (44, 30, 326, 760)  # the Devices pane of a 1440 x 1000 shot
before, after = rows("state-before-rows.json"), rows("state-after-rows.json")
names_before = {row["name"] for row in before["rows"]}
names_after = {row["name"] for row in after["rows"]}
gone = [row for row in before["rows"] if row["name"] not in names_after]
esc = html.escape

SOURCES = [
    ("Rig file <code>~/.config/io-diagnostics/expected.toml</code>: the rig row (\"1-DOF test rack · 0/2 adapters · 0/13 boards\"), "
     "ExpectedAbsent / RetiredDevice / gearbox-ratio lines, and <code>IO_DIAGNOSTICS_EXPECTED</code> telling each driver which boards to call missing",
     "gated: <code>Host.shown_setup</code> is an empty setup while <code>show_expected</code> is off; Expect / Forget / Retire still edit the real file",
     "View options → Expected setup, or <code>show_expected = true</code> in settings.toml"),
    ("Composites (the robot-description layer, docs/composition-v1.md) from the same file", "gated by the same switch (refresh reads <code>shown_setup</code>)",
     "same switch"),
    ("\"expected, not on USB\" and \"Recently seen\" lines on the Computer (seen-devices memory, plugin describes)",
     "gated: <code>Host._absent_rows</code> returns nothing while off", "same switch"),
    ("Rows remembered from an earlier session (the roster ledger) and boards that went silent, plus their \"CAN n stopped answering\" bus line",
     "gated: <code>tree.not_answering</code> drops every non-OS row whose presence is stale (and what is under it) before the rows are summarized; "
     "the stopped-answering line is not posted. OS rows (USB, PCI, net, tty, video) always stay", "same switch"),
    ("Firmware twins of the hyper box's parts: Hikrobot MV-CL043 (the \"Haiku robot\"), CHNSpec SWIR240, Halogen lamps relay",
     "removed from the default run: <code>enabled = false</code> in <code>plugins.d/driver_hikrobot.toml</code>, <code>driver_chnspec.toml</code>, "
     "<code>driver_iot_relay.toml</code>", "<code>io-diagnostics serve --enable driver_hikrobot</code> (one run), or <code>enabled = true</code>"),
    ("Entity page \"Expected setup\" fold", "shown only with the switch on", "same switch"),
]

LSUSB_MAP = [
    ("1a40:0101 Terminus hub", "USB2.0 HUB", "hidden (unclaimed hub; Show hidden)"),
    ("05e3:0610 Genesys hub", "USB2.1 Hub", "hidden (unclaimed hub)"),
    ("048d:5702 ITE RGB LED controller", "ITE Device", "hidden (unclaimed)"),
    ("2f68:0082 DURGOD K320 keyboard", "DURGOD Taurus K320", "hidden (unclaimed)"),
    ("046d:c092 G203 mouse", "G203 LIGHTSYNC Gaming Mouse", "hidden (unclaimed)"),
    ("046d:08b6 Logi C920e", "Logi Webcam C920e", "hidden (unclaimed: no driver)"),
    ("1209:2323 candleLight = fdcanusb 272813EF (port 1-3, ttyACM0 + can0)", "fdcanusb · 272813EF", "shown"),
    ("0483:5740 fdcanusb 12038DC8 (port 1-7, ttyACM1)", "fdcanusb · 12038DC8", "shown, ? (no deployment reads it)"),
    ("3564:fef4 OBSBOT Tiny 4K", "OBSBOT Tiny 4K", "shown"),
    ("328f:00c0 EMEET PIXY", "EMEET PIXY", "shown"),
    ("8086:0b5b RealSense D405", "Intel(R) RealSense(TM) Depth Camera 405 · 130523071221", "shown"),
]


def table(head, body) -> str:
    return ("<table><thead><tr>" + "".join(f"<th>{cell}</th>" for cell in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in line) + "</tr>" for line in body) + "</tbody></table>")


def present(name: str) -> str:
    return "yes" if name in names_after else "<b>no</b>"


page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Only what is plugged in</title>
<style>
:root{{--bg:#fbfaf7;--fg:#1d1d1b;--mute:#6b6a65;--line:#e3e1da;--card:#fff;--ok:#1f7a4d;--bad:#a23b2a}}
@media (prefers-color-scheme:dark){{:root{{--bg:#181816;--fg:#ecebe6;--mute:#a19f97;--line:#34332f;--card:#22211f;--ok:#5cc98f;--bad:#ef8a76}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;padding:24px 16px 64px}}
main{{max-width:1080px;margin:0 auto}} h1{{font-size:26px;margin:0 0 6px}} h2{{font-size:19px;margin:34px 0 10px;border-top:1px solid var(--line);padding-top:18px}}
.verdict{{font-size:17px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}
.pair{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}} figure{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px}}
figure img{{width:100%;height:auto;display:block;border-radius:6px}} figcaption{{color:var(--mute);font-size:13px;margin-top:6px}}
table{{border-collapse:collapse;width:100%;font-size:13.5px;background:var(--card)}} th,td{{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:color-mix(in srgb,var(--line) 45%,transparent)}} code,pre{{font:12.5px ui-monospace,Menlo,monospace}} pre{{background:var(--card);border:1px solid var(--line);padding:10px;overflow:auto;border-radius:8px}}
.mute{{color:var(--mute)}} .wrap{{overflow-x:auto}}
</style></head><body><main>
<h1>Only what is plugged in</h1>
<p class="mute">io-monitor · 2026-12-11 · PEP 0021 · landed {esc(SHA)}</p>
<p class="verdict"><b>The Devices tree, its header counts and the chip now show only what is plugged in and answering.</b> The rig row, the three
hyper-box firmware twins (incl. the Hikrobot "Haiku robot" camera), "expected, not on USB" lines and remembered or silent rows are gone by
default; one switch (View options → <i>Expected setup</i>) brings the expectation view back, live, no restart.</p>

<h2>Before / after — the real host on bam-GPU</h2>
<div class="pair">
<figure><img alt="before" src="{jpeg('before.png', TREE)}"><figcaption>Before (origin/main, 18:49): rig row on top, Halogen lamps, CHNSpec, Hikrobot under bam-GPU; header ? 2 ⚠ 1</figcaption></figure>
<figure><img alt="after" src="{jpeg('after.png', TREE)}"><figcaption>After (this change, 19:02): only devices on this PC; header ? 1 ✖ 2 — every mark is on a present device</figcaption></figure>
<figure><img alt="expected on" src="{jpeg('after-expected-on.png', TREE)}"><figcaption>Switch on: the rig row comes back within 0.3 s, no restart</figcaption></figure>
</div>
<figure style="margin-top:16px"><img alt="after, full page" src="{jpeg('after.png', width=1100)}"><figcaption>After, full page: the entity page no longer carries an "Expected setup" fold</figcaption></figure>

<h2>Same minute, same machine: origin/main vs this change (GET /api/v1/state)</h2>
{table(["", "origin/main", "this change"], [
    ["rows in the tree (incl. hidden)", len(before["rows"]), len(after["rows"])],
    ["header counts", esc(json.dumps(before["counts"])), esc(json.dumps(after["counts"]))],
    ["chip", esc(before["chip"]), esc(after["chip"])],
])}
<p>Rows the change removed:</p>
{table(["row", "kind", "why it was there"], [[esc(row["name"]), row["kind"], "rig file" if row["kind"] == "rig" else "firmware twin (not on this PC)"] for row in gone])}
<p>What still flags (all on present devices): {"; ".join(esc(f"{level} {name}: {message}") for level, name, message in after["attention"])}</p>
<p class="mute">The ✖ errors are not from this change: a peer's robot_msgs 0.37.0 (016b315, 18:57, "Settings → Config") renamed the config schemas, so the
running like_keras deployments (started 17:10–17:24) speak the old hash. origin/main shows the same errors at the same minute. They also
hide the CAN boards under 272813EF until the deployments are restarted; at 18:47 the boards were heard and drawn (CAN 1, 11–15).</p>

<h2>Tree vs <code>lsusb</code></h2>
<div class="wrap">{table(["lsusb", "tree row", "in the default tree"], [[esc(a), esc(b), esc(c)] for a, b, c in LSUSB_MAP])}</div>
<p class="mute">Every lsusb device (root hubs aside) has its row; "hidden" rows are the existing eye toggle (unclaimed devices), one click away under "Show N hidden".
Nothing in the tree is absent from lsusb / PCI / the Computer's own parts.</p>
<details><summary>raw lsusb and /dev/serial/by-id</summary><pre>{esc(read('lsusb.txt'))}\n{esc(read('by-id.txt'))}</pre></details>

<h2>Every source of un-observed rows, and its undo</h2>
{table(["source", "what changed", "undo"], SOURCES)}

<h2>Proof</h2>
<ul>
<li><b>Failing first:</b> <code>tests/test_observed_only.py</code> (4 tests) written before the code; red on the old host
(a stale CAN 15 row; the rig row surviving the switch; header <code>{{'warn': 2, 'stale': 1}}</code>), green after. It covers: nothing un-observed
in the default tree (every row is an OS row or heard/live), no rig/composite, no expectation lines, empty header counts, the drivers get an
empty expectation; the ruler (the same rack with the view on draws the rig, CAN 15, ExpectedAbsent, NotHeard); the switch at runtime;
a device unplugged at runtime leaves and one plugged in appears with its boards, no restart.</li>
<li><b>Suites:</b> <pre>{esc(read('tests.txt'))}</pre></li>
<li><b>Real app:</b> headless Chrome against the live host on :8871 (copies of the config and state dirs, so Zach's settings.toml was never
written); the View options switch clicked on and off; no page errors.</li>
<li><b>Not proved:</b> a physical unplug on this PC (nothing was unplugged; the runtime path is the fake-OS test plus the existing udev refresh).</li>
</ul>
</main></body></html>
"""
with open(OUT, "w", encoding="utf-8") as handle:
    handle.write(page)
print(OUT, f"{os.path.getsize(OUT) / 1024:.0f} KB")
