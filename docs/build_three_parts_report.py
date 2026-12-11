"""Builds the lane three-parts report: the line-scan camera, the hyperspectral camera, the workcell lamps and the conveyor belt in
RobotDx, from the screenshots and measured.json that tests/test_three_parts_pages.js and tests/test_conveyor_part_pages.js write
with IO_DIAG_SHOTS. Self-contained HTML (JPEG data URIs), so it goes to the main checkout's gitignored reports/media/.

    uv run --project /home/bam/io-diagnostics python /home/bam/io-diagnostics/docs/build_three_parts_report.py --parts <shots dir> --conveyor <shots dir> --out <html>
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
    ("hikrobot", "Hikrobot MV-CL043-A1GC line-scan camera", "plugins.d/driver_hikrobot.toml · driver_hikrobot befc552 · CAMERA_RGB",
     ["diagnostics", "stream", "frame", "settings"]),
    ("chnspec", "CHNSpec FS-19S hyperspectral camera", "plugins.d/driver_chnspec.toml · driver_chnspec 069b990 · CAMERA_HYPERSPECTRAL",
     ["diagnostics", "stream", "frame", "settings"]),
    ("lamps", "Workcell lamps (relay-switched halogens)", "plugins.d/driver_iot_relay.toml · driver_iot_relay 3aba2a2 · LIGHT",
     ["diagnostics", "state", "command", "settings"]),
]
CONVEYOR = ["state", "command", "settings", "board-can51"]


def jpeg(path: Path) -> str:
    image = Image.open(path).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=72, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def measured_rows(measured: list[dict], prefix: str) -> str:
    rows = []
    for item in measured:
        if not item["what"].startswith(prefix):
            continue
        rows.append(f"<tr><td>{html.escape(item['what'])}</td><td>{item.get('x')},{item.get('y')}</td><td>{item.get('w')}×{item.get('h')}</td>"
                    f"<td>{'yes' if item.get('visible') else 'NO'}</td><td>{'yes' if item.get('onTop') else 'NO'}</td>"
                    f"<td class={'ok' if item['ok'] else 'bad'}>{'PASS' if item['ok'] else 'FAIL'}</td></tr>")
    return ("<table><thead><tr><th>element</th><th>x,y</th><th>size</th><th>visible</th><th>on top</th><th></th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table>")


def figure(path: Path, caption: str) -> str:
    return f'<figure><img loading="lazy" src="{jpeg(path)}" alt="{html.escape(caption)}"><figcaption>{html.escape(caption)}</figcaption></figure>'


def build(parts: Path, conveyor: Path) -> str:
    measured_parts = json.loads((parts / "measured.json").read_text())
    measured_belt = json.loads((conveyor / "measured.json").read_text())
    body = []
    for key, title, source, tabs in PARTS:
        shots = "".join(figure(parts / f"{key}-{tab}.png", f"{title} · {tab.title()}") for tab in tabs if (parts / f"{key}-{tab}.png").exists())
        body.append(f"<section><h2>{html.escape(title)}</h2><p class=dim>{html.escape(source)} · every tab: the real driver on its "
                    f"<b>firmware twin</b>, through the shipped declaration, on a lane server (:8841)</p><div class=grid>{shots}</div>"
                    f"<details><summary>measured (getBoundingClientRect)</summary>{measured_rows(measured_parts, key)}</details></section>")
    shots = "".join(figure(conveyor / f"conveyor-{tab}.png", f"conveyor (CAN 51) · {tab}") for tab in CONVEYOR if (conveyor / f"conveyor-{tab}.png").exists())
    body.append("<section><h2>Conveyor belt (CAN 51)</h2><p class=dim>plugins.d/moteus_servo.toml + <code>--conveyor 51</code> · "
                "driver_moteus 055e17c · CONVEYOR · <b>fixture</b>: driver_moteus' diagnose on its fake bus, replayed on F1's fdcanusb "
                f"(lane server :8842)</p><div class=grid>{shots}</div><details><summary>measured (getBoundingClientRect)</summary>"
                f"{measured_rows(measured_belt, '')}</details></section>")
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>RobotDx three parts + belt</title><style>
:root{{--bg:#fff;--fg:#1d1d1f;--dim:#666;--line:#e3e3e3;--ok:#1a7f37;--bad:#c62828;--card:#fafafa}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151515;--fg:#eee;--dim:#aaa;--line:#333;--ok:#4caf50;--bad:#ef5350;--card:#1e1e1e}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;max-width:1240px;margin:0 auto;padding:16px}}
.dim{{color:var(--dim)}} code{{font-size:13px}} h1{{font-size:24px}} h2{{margin-top:36px;border-bottom:1px solid var(--line)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px}}
figure{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px}} img{{width:100%;display:block;border-radius:4px}}
figcaption{{font-size:13px;color:var(--dim);padding-top:4px}} table{{border-collapse:collapse;font-size:13px;width:100%}}
td,th{{border-bottom:1px solid var(--line);padding:3px 6px;text-align:left}} .ok{{color:var(--ok)}} .bad{{color:var(--bad)}}
ul li{{margin:4px 0}}</style></head><body>
<h1>RobotDx: line-scan camera, hyperspectral camera, lamps and the conveyor belt</h1>
<p><b>Four parts now have RobotDx rows and contract-page tabs. All of it runs on twins or fixtures; no real hardware was touched (hardware off, 2026-12-10).</b>
The two cameras and the lamps run their real drivers on firmware twins under this Computer. The belt is driver_moteus' own diagnose
on its fake bus, replayed. The Command tabs are each contract's read-only form. The console-style Command panel, like the moteus one,
waits for the camera-command lane's generalized console.</p>
<ul>
<li><b>Seeing the cameras live from Linux</b> needs a remote route that is not built yet. The recommended next step is the same plugin command behind <code>ssh win-b</code> (docs/remote-parts.md).</li>
<li><b>The lamps' real route exists</b> (HTTP to 192.168.1.66:8765). It was not called tonight. Going real means dropping the wrapper's <code>--relay firmware_twin</code>.</li>
<li><b>Driver gaps (reported, not patched):</b> the lamps' Identify action crashes (driver_iot_relay <code>diagnostics.act</code>). The cameras' Settings forms show types, not values (their config keys are not the contract's fields). <code>--conveyor 51</code> alone does not scan CAN 51 (driver_moteus <code>SCAN_RANGE</code> 1-32).</li>
</ul>
{''.join(body)}
</body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parts", type=Path, required=True)
    parser.add_argument("--conveyor", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(build(args.parts, args.conveyor))
    print(args.out, args.out.stat().st_size)


if __name__ == "__main__":
    main()
