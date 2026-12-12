"""Build the handoff report for "a device's page and Utilities come from its contract" (PEP 0018, build contract v1, 2026-12-11):
one self-contained HTML page, verdict first.

    /usr/bin/python3 /home/bam/io-monitor/docs/build_pages_utilities_report.py

Reads the stills, hero clip and the recorder's observed rows from MEDIA (made by docs/record_pages_utilities.js against a real
server started from origin/main; how is in the "How the pictures were taken" section below). Second version, same file: re-recorded
on origin/main cb640fe after the PEP 0018 fix lane (9fa86b1..63ed07e) closed the gaps the first version listed. Writes
reports/media/pages-utilities-2026-12-11.html when it inlines media (it does), else reports/pages-utilities-2026-12-11.html.
Both paths are in the MAIN checkout, so the report never lives in a worktree a sweep deletes.
"""

from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path

from PIL import Image

MAIN = Path("/home/bam/io-monitor")
DATE = "2026-12-11"
MEDIA = MAIN / "reports" / "media" / f"pages-utilities-{DATE}"
JPEG_QUALITY = 68
STILL_WIDTH = 1120  # WHY: keeps the media page under the desktop preview's ~1.9 MB; text stays legible at this width
TOP_BAR, STATUS_BAR = 30, 32  # WHY crop: the GNOME-like top bar and the app's status line carry nothing this report is about

LABEL = {"live": "live", "cached": "last seen", "standard": "standard", "ownerless": "owner-free", "plugin": "plugin", "host": "host"}

# ---- what landed, read off `git log` on 2026-12-11 (each verified `merge-base --is-ancestor <sha> origin/main`) -------------
LANDED = [
    ("robot_drivers", "2240400", "A", "contracts.json (every contract's page + utilities) ships in the wheel; registry match "
     "contract/children; owner-free utility fields; PEP 0007 (RobotDx may call launch on a press)"),
    ("robot_components", "c5cfeb3", "C", "every typed component's DESCRIBE carries params.utilities (the driver's live list)"),
    ("driver_moteus", "4ec5c25", "D", "the owner exposes <child>__request / __response, so a utility is an lk call"),
    ("driver_moteus", "86907ad", "B", "driver_moteus.ownerless: the five owner-free servo utilities, one UtilityResult line"),
    ("driver_realsense", "11c10ea", "B", "every match is camera/rgbd; owner-free update_firmware, calibrate, reboot"),
    ("driver_obsbot", "d044c86", "B", "every match names camera/rgb"),
    ("driver_computer", "74059e0", "B", "each match names its contract (compute, cpu, memory, gpu, fan, disk, network_interface)"),
    ("io-monitor", "1280569", "E", "new stdlib modules: contract catalog, registry page, merge rule, last-seen cache, launcher seam"),
    ("io-monitor", "ffe688e", "F", "acceptance tests, committed red first (24 of 26 red)"),
    ("io-monitor", "052b94a", "F", "the wire: host, registry, subscriber, runner, Utilities tab, contract page; PEP 0018"),
    ("io-monitor", "9fa86b1", "fix", "acceptance tests for the six gaps, committed red first"),
    ("io-monitor", "8766253", "fix", "owner-free runs in robot_drivers' runner stack (PEP 0020); --new-id; last seen on <device>; "
     "registry note on State; header menu chips + owner-down grey"),
    ("io-monitor", "fffd9fe", "fix", "menu chip beside the title, not inside it"),
    ("io-monitor", "63ed07e", "fix", "start line uses start_owner's own title, \u201cStart deployment\u201d (PEP 0019 amendment)"),
    ("io-monitor", "d80700a", "peer", "launcher seam on like_keras: ensure() runs lk start <device> --timeout S (robot-drivers launch gone)"),
]

MERGE = [
    ("plugin", "plugin", "the plugin file's own actions (entity.actions)", "1 (wins)"),
    ("ownerless", "owner-free", "registry [[driver.utility]] with needs_owner = false; runs in robot_drivers' runner stack: "
     "~/robot_drivers/.venv/bin/python3 -I -c <shim> <driver> <module> (PEP 0020)", "2"),
    ("live", "live", "the running owner's DESCRIBE params.utilities, read over like_keras", "3"),
    ("cached", "last seen", "the last live list, kept in state/utilities/<driver>/<version>.json with seen_on {device, name, time}; "
     "on another device the chip reads \u201clast seen on <name>\u201d", "4"),
    ("standard", "standard", "the contract's own UTILITIES in robot_drivers' contracts.json", "5"),
    ("host", "host", "RobotDx's own: reset_port, start_owner", "6 (last)"),
]

STATES = [
    ("live / last seen / standard", "normal evaluation", "ready, greyed, starts_owner = true; pressing starts the owner, then runs",
     "blocked: no owner answers and no launcher yet"),
    ("owner-free, exclusive", "blocked: needs the device free: stop its running deployment first (lk stop …)", "ready", "ready"),
    ("owner-free, not exclusive", "ready", "ready", "ready"),
    ("host start_owner", "nothing_to_do (“the owner is running”)", "ready", "blocked (NoLauncher)"),
]


def esc(text) -> str:
    return html.escape(str(text))


def still(name: str) -> str | None:
    path = MEDIA / f"{name}.png"
    if not path.is_file():
        return None
    image = Image.open(path).convert("RGB")
    image = image.crop((0, TOP_BAR, image.width, image.height - STATUS_BAR))
    image = image.resize((STILL_WIDTH, round(image.height * STILL_WIDTH / image.width)), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def blob(name: str, mime: str) -> str | None:
    path = MEDIA / name
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode() if path.is_file() else None


def observed(phase: str) -> dict:
    path = MEDIA / f"{phase}.json"
    return {item["name"]: item for item in json.loads(path.read_text()) if "name" in item} if path.is_file() else {}


def chips(rows) -> str:
    # WHY split on " on ": "last seen on fdcanusb" is still the last-seen colour
    return " ".join(f'<span class="chip src-{esc(r["chip"].split(" on ")[0].replace(" ", "-"))}{" down" if r["down"] else ""}">{esc(r["name"])}'
                    f' · {esc(r["chip"])}</span>' for r in rows)


def figure(name: str, caption: str, observed_rows=None) -> str:
    data = still(name)
    if not data:
        return f'<p class="missing">missing still: {esc(name)}</p>'
    rows = f'<div class="rows">{chips(observed_rows)}</div>' if observed_rows else ""
    return f'<figure><img src="{data}" alt="{esc(caption)}" loading="lazy"><figcaption>{esc(caption)}{rows}</figcaption></figure>'


def pair(light: str, dark: str, caption: str, rows) -> str:
    # WHY light full width, dark folded: side by side, the app's 12 px text was too small to read; dark is the theme proof
    return (f'<div class="one">{figure(light, caption + " — light", rows)}</div>'
            f'<details class="dark"><summary>the same in dark</summary><div class="one">{figure(dark, caption + " — dark")}</div></details>')


# ---- the seam diagram (inline SVG; colours are CSS variables so it reads in light and dark) -------------------------------
BOXES = [
    ("Registry", "WHAT it is", "robot_drivers registry · each driver's robot-driver.toml",
     ["matches: vid:pid + product → driver", "contract key (can_bus) + children", "owner-free utilities (module, exclusive)"],
     "each driver repo"),
    ("Contract catalog", "HOW it looks", "robot_drivers/contracts.json, in the wheel",
     ["each contract's page (sections, panels)", "its standard utilities", "read as data: no import, no subprocess"],
     "robot_drivers (lane A)"),
    ("Live owner", "WHAT it can do NOW", "like_keras attach socket · DESCRIBE",
     ["params.utilities per component", "<child>__request → lk call", "list cached as “last seen”"],
     "driver owner · robot_components"),
    ("Launcher", "makes NOW true", "lk start <device> (d80700a)",
     ["called only on a confirmed real run", "dry run starts nothing", "lk-usb:<key> user unit"],
     "like_keras · robot_drivers resolver"),
]


def diagram() -> str:
    width, box_w, box_h, gap, top = 1212, 262, 178, 44, 20
    parts = [f'<svg viewBox="0 0 {width} 390" role="img" aria-label="Registry to contract catalog to live owner to launcher, merged by RobotDx" '
             'xmlns="http://www.w3.org/2000/svg" class="seam">',
             '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
             '<path d="M0,0 L10,5 L0,10 z" class="ah"/></marker></defs>']
    centres = []
    for index, (title, role, where, lines, owner) in enumerate(BOXES):
        x = 16 + index * (box_w + gap)
        centres.append(x + box_w / 2)
        parts.append(f'<rect x="{x}" y="{top}" width="{box_w}" height="{box_h}" rx="10" class="box b{index}"/>')
        parts.append(f'<rect x="{x}" y="{top}" width="{box_w}" height="26" rx="10" class="strip b{index}"/>'
                     f'<rect x="{x}" y="{top + 16}" width="{box_w}" height="10" class="strip b{index}"/>')
        parts.append(f'<text x="{x + 12}" y="{top + 18}" class="own">{esc(owner)}</text>')
        parts.append(f'<text x="{x + 12}" y="{top + 50}" class="ttl">{esc(title)}</text>')
        parts.append(f'<text x="{x + box_w - 12}" y="{top + 50}" class="role" text-anchor="end">{esc(role)}</text>')
        parts.append(f'<text x="{x + 12}" y="{top + 72}" class="where">{esc(where)}</text>')
        for line_no, line in enumerate(lines):
            parts.append(f'<text x="{x + 12}" y="{top + 100 + line_no * 22}" class="line">• {esc(line)}</text>')
        if index:
            parts.append(f'<line x1="{x - gap + 4}" y1="{top + box_h / 2}" x2="{x - 4}" y2="{top + box_h / 2}" class="arrow" marker-end="url(#arrow)"/>')
    merge_y, merge_x, merge_w = 280, 140, width - 280
    for centre in centres:
        parts.append(f'<line x1="{centre}" y1="{top + box_h + 2}" x2="{max(merge_x + 20, min(centre, merge_x + merge_w - 20))}" '
                     f'y2="{merge_y - 3}" class="feed" marker-end="url(#arrow)"/>')
    parts.append(f'<rect x="{merge_x}" y="{merge_y}" width="{merge_w}" height="92" rx="10" class="box merge"/>')
    parts.append(f'<text x="{merge_x + 14}" y="{merge_y + 24}" class="ttl">RobotDx (io-monitor): one page + one Utilities list per row</text>')
    parts.append(f'<text x="{merge_x + 14}" y="{merge_y + 48}" class="line">page: the owner\'s reading when one runs, else the registry contract\'s page '
                 '(source “registry”, owner_state down)</text>')
    parts.append(f'<text x="{merge_x + 14}" y="{merge_y + 70}" class="line">utilities: device_utilities.merge — plugin › owner-free › live › last seen › '
                 'standard › host, deduped by name; owner down → greyed + Start owner</text>')
    parts.append("</svg>")
    return "".join(parts)


CSS = """
:root{--bg:#fbfbfa;--ink:#1d2125;--muted:#5d6670;--card:#fff;--line:#e2e4e7;--ok:#1a7f37;--warn:#9a6700;--bad:#b42318;--accent:#2563eb;
--b0:#e8f0fe;--b1:#eaf6ec;--b2:#fff4e0;--b3:#f3eafd;--s0:#2563eb;--s1:#1a7f37;--s2:#b76e00;--s3:#7c3aed}
:root[data-theme=dark]{--bg:#141619;--ink:#e6e7e9;--muted:#9aa3ad;--card:#1d2024;--line:#30343a;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--accent:#6ea8fe;
--b0:#1a2740;--b1:#16301f;--b2:#33270f;--b3:#2a1d40;--s0:#6ea8fe;--s1:#3fb950;--s2:#e3a23c;--s3:#b28cff}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#141619;--ink:#e6e7e9;--muted:#9aa3ad;--card:#1d2024;--line:#30343a;--ok:#3fb950;
--warn:#d29922;--bad:#f85149;--accent:#6ea8fe;--b0:#1a2740;--b1:#16301f;--b2:#33270f;--b3:#2a1d40;--s0:#6ea8fe;--s1:#3fb950;--s2:#e3a23c;--s3:#b28cff}}
*{box-sizing:border-box}main{overflow-wrap:anywhere}@media (max-width:820px){table{display:block;overflow-x:auto}}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1240px;margin:0 auto;padding:28px 16px 80px}h1{font-size:24px;line-height:1.3;margin:0 0 6px}h2{font-size:19px;margin:40px 0 10px;
padding-top:8px;border-top:1px solid var(--line)}h3{font-size:15px;margin:22px 0 6px}p,li{max-width:980px}.muted{color:var(--muted)}
code{font:13px ui-monospace,SFMono-Regular,Menlo,monospace;background:color-mix(in srgb,var(--line) 55%,transparent);padding:1px 5px;border-radius:4px}
.verdict{font-size:17px;padding:14px 16px;border-left:4px solid var(--ok);background:var(--card);border-radius:8px;margin:14px 0}
table{border-collapse:collapse;width:100%;margin:10px 0;background:var(--card);font-size:14px}th,td{border:1px solid var(--line);padding:7px 10px;
text-align:left;vertical-align:top}th{background:color-mix(in srgb,var(--line) 40%,var(--card))}
figure{margin:0;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}figure img{display:block;width:100%;height:auto}
figcaption{padding:8px 12px;font-size:13px;color:var(--muted)}.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:12px 0}
.one{margin:12px 0}details.dark{margin:-4px 0 16px}details.dark summary{cursor:pointer;color:var(--muted);font-size:13px}@media (max-width:820px){.pair{grid-template-columns:1fr}}
.rows{margin-top:6px;display:flex;flex-wrap:wrap;gap:5px}.chip{font:12px ui-monospace,monospace;border:1px solid var(--line);border-radius:999px;padding:1px 8px;color:var(--ink)}
.chip.down{opacity:.55;border-style:dashed}.src-live{border-color:var(--ok)}.src-last-seen{border-color:var(--warn)}.src-owner-free{border-color:var(--s3)}
video{display:block;width:100%;height:auto;background:#000}.hero{border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:12px 0}
.seam{width:100%;height:auto;margin:8px 0}.seam .box{stroke:var(--line);stroke-width:1.2}.seam .b0{fill:var(--b0)}.seam .b1{fill:var(--b1)}
.seam .b2{fill:var(--b2)}.seam .b3{fill:var(--b3)}.seam .merge{fill:var(--card);stroke:var(--accent)}.seam .strip.b0{fill:var(--s0)}
.seam .strip.b1{fill:var(--s1)}.seam .strip.b2{fill:var(--s2)}.seam .strip.b3{fill:var(--s3)}.seam .strip{stroke:none}
.seam text{fill:var(--ink);font-family:system-ui,sans-serif}.seam .own{fill:#fff;font-size:11.5px;font-weight:600}.seam .ttl{font-size:15px;font-weight:700}
.seam .role{font-size:11px;font-weight:700;fill:var(--muted)}.seam .where{font-size:11.5px;fill:var(--muted)}.seam .line{font-size:12.5px}
.seam .arrow,.seam .feed{stroke:var(--muted);stroke-width:1.6;fill:none}.seam .feed{stroke-dasharray:4 4}.seam .ah{fill:var(--muted)}
.tag{display:inline-block;font-size:12px;font-weight:700;padding:1px 7px;border-radius:5px;background:color-mix(in srgb,var(--warn) 18%,transparent);color:var(--warn)}
.found{border-left:4px solid var(--warn);background:var(--card);padding:10px 14px;border-radius:8px;margin:12px 0}
"""


def landed_table() -> str:
    rows = "".join(f"<tr><td>{esc(repo)}</td><td><code>{esc(sha)}</code></td><td>{esc(lane)}</td><td>{esc(what)}</td></tr>"
                   for repo, sha, lane, what in LANDED)
    return f"<table><tr><th>repo</th><th>sha (origin/main)</th><th>lane</th><th>what</th></tr>{rows}</table>"


def build() -> str:
    standard, up, cached = observed("standard"), observed("up"), observed("cached")
    hero_mp4 = blob("hero.mp4", "video/mp4")
    # WHY a sibling file, not inlined: the GIF is the fallback only, and inlined it pushed the page past the ~1.9 MB preview limit
    hero_gif = f"pages-utilities-{DATE}/hero.gif" if (MEDIA / "hero.gif").is_file() else None
    hero_answers = json.loads((MEDIA / "hero.json").read_text())["answers"] if (MEDIA / "hero.json").is_file() else []
    blocked = sum(1 for a in hero_answers if "blocked" in a)
    dry = [a["answer"]["result"] for a in hero_answers if "answer" in a and "result" in a["answer"]]

    def rows(table, name):
        return table.get(name, {}).get("rows")

    state_note = standard.get("standard-adapter-state-light", {}).get("registryNote") or {}
    note_text = (state_note.get("now") or ["(not found)"])[0]
    note_count, note_after = len(state_note.get("now") or []), len(state_note.get("afterPoll") or [])
    hint_text = (cached.get("cached-adapter2-menu-light", {}).get("hints") or ["(no hint found)"])[0]

    merge_rows = "".join(f'<tr><td><code>{esc(s)}</code></td><td><span class="chip src-{esc(c.replace(" ", "-"))}">{esc(c)}</span></td>'
                         f"<td>{esc(w)}</td><td>{esc(p)}</td></tr>" for s, c, w, p in MERGE)
    state_rows = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td><td>{esc(c)}</td><td>{esc(d)}</td></tr>" for a, b, c, d in STATES)
    dry_rows = "".join(f"<tr><td><code>{esc(r.get('action'))}</code></td><td>{esc(r.get('registered_by'))}</td><td>{esc(r.get('outcome'))}</td>"
                       f"<td>{esc(r.get('will_start_owner'))}</td><td>{esc(r.get('message'))}</td></tr>" for r in dry)
    video = (f'<div class="hero"><video controls autoplay muted loop playsinline src="{hero_mp4}">'
             f'{"<img src=" + chr(34) + hero_gif + chr(34) + " alt=" + chr(34) + "hero clip (GIF fallback)" + chr(34) + ">" if hero_gif else ""}'
             "</video></div>") if hero_mp4 else '<p class="missing">hero clip missing</p>'

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Device pages and Utilities</title><style>{CSS}</style></head><body><main>
<h1>A device's page and Utilities now come from its contract, before any owner runs</h1>
<p class="muted">RobotDx (io-monitor) · build contract v1 + PEP 0018 · {DATE}</p>

<div class="verdict"><b>Plug in an fdcanusb with no deployment and RobotDx already shows its CAN-bus page and its Utilities. The State tab
now says where that page comes from, and the header Utilities ▾ menu draws the same source chips, grey and one Start deployment line as the
tab. A list seen on another adapter says so (“last seen on fdcanusb”). Owner-free utilities run in robot_drivers' runner stack.</b><br>
The six gaps of the first version are fixed on io-monitor <code>origin/main</code> @ <code>63ed07e</code> (tests red first in
<code>9fa86b1</code>). These pictures are re-recorded from <code>cb640fe</code>. <b>Not proved on hardware:</b> no utility was run for real,
the runner-stack argv was proved offline only, and <i>live</i> was seen only on the stand-in owner (an ideal-servo twin).</div>

<div class="found"><span class="tag">FIXED SINCE THE FIRST VERSION</span> The registry note that never showed now shows once on the State tab
and stays once through the live poll (read from the page: 1 line now, 1 after 2.6 s). The header menu, which had no chip or grey, now has
both. The last-seen list on the belt's adapter 12038DC8 still comes from 272813EF, but now it says “last seen on fdcanusb”. Evidence for
each fix is under <i>Done and proved</i>.</div>

<h2>The hero: deployment stopped → Utilities → dry-run Check communication → Start deployment's Run page</h2>
<p class="muted">Recorded from the real server (origin/main cb640fe) on this machine's USB tree, right after the stand-in owner stopped. The
captions quote the server's real JSON answers: the dry runs now name <code>lk start &lt;device&gt;</code>, the launcher that replaced
<code>robot-drivers launch</code> in <code>d80700a</code>. Every non-dry POST was aborted in the browser, and the page's run step was a no-op,
so nothing was launched ({blocked} real-run posts blocked). The server ran with a private <code>XDG_RUNTIME_DIR</code>, so it could not reach
the real deployments. The user manager's 4 running <code>lk-usb:*</code> units were still running afterwards; this is the same set the verifier listed earlier.</p>
{video}
<table><tr><th>dry run</th><th>registered by</th><th>outcome</th><th>will start owner</th><th>server's message</th></tr>{dry_rows}</table>

<h2>The seam: what it is → how it looks → what it can do now → make “now” true</h2>
{diagram()}
<p class="muted">A coloured strip names who owns each box. RobotDx imports none of them. The registry is read from TOML, the catalog
as JSON from the driver's own env (falling back to <code>~/robot_drivers</code>), the owner over its like_keras socket, and the launcher
as a CLI subprocess.</p>

<h2>1 · No owner has ever run: the page and Utilities from the registry contract alone</h2>
<p>fdcanusb 272813EF in port 1-3, fresh state directory. Page source <code>registry</code>, id <code>can_bus</code>, children
<code>servo, conveyor</code>. check_comms, reset and identify come from the contract (<i>standard</i>): greyed, still runnable,
<code>starts_owner</code>. The State tab now opens with the registry note: <i>“{esc(note_text)}”</i>
(found {note_count} time(s) on load, {note_after} after two live-poll ticks).</p>
{pair("standard-adapter-utilities-light", "standard-adapter-utilities-dark", "fdcanusb 272813EF · Utilities, no owner, never seen one", rows(standard, "standard-adapter-utilities-light"))}
{pair("standard-adapter-state-light", "standard-adapter-state-dark", "the same adapter · State: the registry note on top, then the CAN bus page drawn from contracts.json, no values yet", None)}

<h2>2 · The owner is up (stand-in): live utilities, owner-free ones blocked</h2>
<p><b>Stand-in, labelled:</b> <code>tests/fixtures/plugins-component/fake_owner.py</code> served IdealCanBus + two IdealServo boards
(CAN 11, 12) as 272813EF's owner. It ran in a private runtime dir under <code>no_device_run.py</code>, so it opened no device and the
real owner (if any) stayed invisible to this server. The board's five owner-free utilities come from the registry
(<code>driver_moteus.ownerless</code>). They are <i>exclusive</i>, so they are blocked while the owner holds the bus.</p>
{pair("up-board-utilities-light", "up-board-utilities-dark", "CAN 11 (board row) · Utilities: live + owner-free", rows(up, "up-board-utilities-light"))}
{pair("up-adapter-utilities-light", "up-adapter-utilities-dark", "fdcanusb 272813EF · Utilities with its owner up: Start owner is nothing_to_do", rows(up, "up-adapter-utilities-light"))}
<div class="one">{figure("up-board-state-light", "CAN 11 · State: the servo page with the owner's readings")}</div>
<h3>The header Utilities ▾ menu: the same chips as the tab</h3>
<p>The menu (<code>app.js</code>, any menu variant) now runs <code>IOUtilitySource.decorateMenu</code>, the helper the tab uses. The board's
five owner-free utilities read <i>owner-free</i>, and their blocked reason is shown under each one (see <i>Left</i> for that reason's wording).</p>
<div class="one">{figure("up-board-menu-light", "CAN 11 · header Utilities menu with the stand-in owner up", rows(up, "up-board-menu-light"))}</div>

<h2>3 · The owner stopped: “last seen”, greyed, Start deployment</h2>
<p>The live list was cached in <code>state/utilities/driver_moteus/&lt;version&gt;.json</code>, now with
<code>seen_on {{device: usb:1209:2323:272813EF@1-3, name: fdcanusb}}</code>. The cache is still keyed by driver and version, not by
device, so 12038DC8 (port 1-7, the belt's adapter), which never had an owner here, offers the same list. The chip now says where it came
from: plain <i>last seen</i> on 272813EF and <i>last seen on fdcanusb</i> on 12038DC8. The header menu says the same, with one
“{esc(hint_text)}” line on top.</p>
{pair("cached-adapter-utilities-light", "cached-adapter-utilities-dark", "fdcanusb 272813EF · Utilities after its owner stopped", rows(cached, "cached-adapter-utilities-light"))}
<div class="one">{figure("cached-adapter2-utilities-light", "fdcanusb 12038DC8 (the belt's adapter) · the same list, now “last seen on fdcanusb”", rows(cached, "cached-adapter2-utilities-light"))}</div>
{pair("cached-adapter2-menu-light", "cached-adapter2-menu-dark", "fdcanusb 12038DC8 · header Utilities menu: chips, grey, one Start deployment line", rows(cached, "cached-adapter2-menu-light"))}

<h2>The merge rule (device_utilities.merge)</h2>
<p>Deduped by <code>name</code>; the first source in this order wins. Inside the owner family the most specific known list wins.
When a live (or else last-seen) list exists, standard names missing from it are dropped (moteus real drops <code>identify</code>).</p>
<table><tr><th>source</th><th>chip</th><th>where it comes from</th><th>precedence</th></tr>{merge_rows}</table>

<h2>The state table</h2>
<table><tr><th>family</th><th>owner up</th><th>owner down, launcher ok</th><th>owner down, no launcher</th></tr>{state_rows}</table>
<p class="muted">A dry run never starts an owner; it answers <code>will_start_owner: true</code>. Only a confirmed real run calls
<code>launcher.ensure</code> → <code>lk start &lt;device&gt; --timeout S</code> (since <code>d80700a</code>). RobotDx issues its own single-use confirm token on
the dry run, and every real run must redeem it (<code>NoDryRun</code> otherwise).</p>

<h2>What landed</h2>
{landed_table()}

<h2>Decision surface</h2>
<h3>Done and proved</h3>
<ul>
<li><b>The six gaps from the first version are fixed</b> on <code>origin/main</code> @ <code>63ed07e</code>: <code>9fa86b1</code> (red tests) →
<code>8766253</code> → <code>fffd9fe</code> → <code>63ed07e</code>. The verifier read the order off <code>git log</code>: the red commit
touches only <code>tests/</code>.
 <ul>
 <li><b>Owner-free runs use the runner stack</b> (<code>io_diagnostics/ownerless_run.py</code>, PEP 0020):
 <code>~/robot_drivers/.venv/bin/python3 -I -c &lt;shim&gt; &lt;driver&gt; &lt;module&gt; --device … --utility …</code>.
  <ul>
  <li>The shim refuses a runner/driver Python minor-version mismatch (exit 2) and puts the driver's paths on <code>PYTHONPATH</code> for child steps.</li>
  <li>Offline proof, under <code>no_device_run.py</code>: a dry <code>check_firmware</code> against the deployed <code>driver_moteus</code> exited 0
  with <code>ok:true</code> and a “would run” plan. The lane got this result and the verifier got it again.</li>
  <li><code>tests/test_device_utilities_runner.py</code> exercises the real <code>~/robot_drivers</code> runner on a temporary driver.</li>
  </ul></li>
 <li><b>Registry note on the State tab:</b> shows once, and still once after two poll ticks. The JS test proves it, and so does this page's
 recorder (section 1).</li>
 <li><b>Header menu chips, grey, one Start deployment line:</b> from the shared <code>web/detail/utility-source.js</code>. Seen in sections 2
 and 3; <code>test_utilities_sources_everywhere.js</code> 10/10.</li>
 <li><b><code>--new-id</code> reaches set_id's owner-free argv:</b> dry run with 7 → <code>--new-id 7</code>; a confirm with 8 is refused NoDryRun.</li>
 <li><b>“last seen on &lt;device&gt;”:</b> <code>utility_cache</code> writes <code>seen_on</code> and still reads older files that lack it.
 Seen in section 3 and in the stored cache file.</li>
 </ul></li>
<li><b>Full suites, the verifier's run in fresh worktrees</b> (<code>937b447</code> before, <code>63ed07e</code> after):
 <ul>
 <li>Python: 14 failed / 1549 passed before, 14 / 1558 after. The 14 failures are the same names, so there are 0 new reds; the 9 extra passes are the runner tests.</li>
 <li>JS: no new reds that survive a rerun. classic_perf, dx_page and camera_streams went red only under load (load average 32–44) and passed on rerun.</li>
 </ul></li>
<li><b>Live, read-only</b> (the verifier, port 8953, and this page, ports 8960–8962): the State note, the menu chips and
<code>seen_on {{here:false}}</code> all show as built. A dry run on a board row whose deployment is up is refused “Blocked”, never NotInstalled.</li>
<li><b>Earlier proof that still holds:</b> lane F's 26 tests; the registry page and standard utilities with no owner; live and owner-free
with the stand-in; last seen after it stopped. Every dry run in the hero returned <code>ok</code> and started nothing.</li>
</ul>
<p><b>Polished after the verifier (<code>797055d</code> red → <code>6bbe0d6</code>, on origin/main):</b></p>
<ul>
<li>The exclusive blocked reason now reads “needs the device free: stop its running deployment first (lk stop &lt;name&gt;)”: no
non-existent <code>lk-owner@</code> unit, no “owner”.</li>
<li>“last seen on” carries the serial when the row name does not: “last seen on fdcanusb 272813EF”.</li>
<li>The dropped coverage is back: an owner-free real run with a forged token, or a spent one, is refused NoDryRun and reaches no runner
(<code>test_ownerless_real_run_needs_robotdxs_own_unspent_token</code>).</li>
<li>Touched suites 51 passed; test_utilities_sources_everywhere.js 10/10, test_utilities_owner_down.js 8/8.</li>
<li>The stills above were recorded before this polish, so they still show the old blocked wording and “last seen on fdcanusb”.</li>
</ul>
<h3>Decided for you (each undoable)</h3>
<ul>
<li><b>driver_computer deployed at <code>74059e0</code></b> (each match names its contract). Roll back:
<code>/home/bam/robot_drivers/.venv/bin/robot-drivers deploy --sha 2047ce761 /home/bam/driver_computer</code>.</li>
<li><b>PEP 0020: an owner-free utility runs in robot_drivers' runner stack</b>, not in the driver's own <code>.venv</code>. One stack, no
version mix. It supersedes that one clause of PEP 0018. Undo:
<code>git -C /home/bam/io-monitor revert 63ed07e fffd9fe 8766253 9fa86b1</code>.</li>
<li><b>The start line reads “Nothing runs this device yet … Start deployment”.</b> It uses the action's own title, following upstream's PEP 0019
amendment, which keeps “owner” out of what a person reads. Undo: revert <code>63ed07e</code>.</li>
<li><b>The fix lane edited its own new acceptance tests during the build</b> (named in its commit messages):
 <ul>
 <li>The mismatch refusal is now proved first, then the env is renamed.</li>
 <li>A child-step assertion was added.</li>
 <li><code>seen_on.device</code> keeps the claim's <code>@port</code>.</li>
 <li>The hint regex accepts “Start owner” or “Start deployment”.</li>
 </ul>
The two old driver-env tests were replaced by a pointer in the red commit.</li>
<li><b>Earlier calls, unchanged:</b>
 <ul>
 <li>PEP 0006's “RobotDx never calls launch” is superseded for a person's press (robot_drivers PEP 0007, io-monitor PEP 0018). Undo:
 <code>git -C /home/bam/io-monitor revert 052b94a ffe688e</code>.</li>
 <li>An owner's <code>reset</code> hides the host's (the host keeps <code>reset_port</code>).</li>
 <li>RobotDx's own confirm token gates every run.</li>
 <li>Registry pages are on only for the live host.</li>
 <li>The catalog falls back to <code>~/robot_drivers</code> while drivers pin an older robot_drivers.</li>
 </ul></li>
</ul>
<h3>Left</h3>
<ul>
<li><b>Owner-free board utilities need a board picker.</b> Board rows exist only after an owner has run, and the exclusive utilities are
blocked while it runs. So a device that no deployment has run yet cannot reach set_id, calibrate and the rest. Next, not blocked.</li>
<li><b>Launcher seam on <code>lk start &lt;device&gt;</code>.</b> The brief said the <code>ensure()</code> swap would wait for the peer
landing like_keras' verbs. <code>git log</code> shows it already landed on <code>origin/main</code> in <code>d80700a</code>
(17:16), and the hero's dry runs answer “would run lk start usb:1209:2323:272813EF@1-3”.
<code>~/robot_drivers/.venv/bin/lk</code> exists. The real start path is not proven: no real run was made.</li>
<li><b>The last-seen cache is per driver, not per device.</b> 12038DC8 (the belt's) is offered a list only 272813EF reported, now
labelled “last seen on fdcanusb 272813EF”; a confirmed press there would still try <code>lk start</code> on it (lk refuses while the belt's
process holds it: <code>held-by-other</code>, exit 11). Kept by design; revisit if it misleads.</li>
<li><b>Not proven live:</b> the runner argv through <code>POST /api/v1/act</code> on a board row. Every board row (can1, can11–15 under
272813EF) has its deployment up, so each one is refused “Blocked” with <code>argv: null</code>. The argv was proved offline only.</li>
<li><b>Looser assertions:</b> <code>seen_on.device</code> is now compared only before the <code>@</code>, and the hint regex also accepts the old
“Start owner” wording. Each has a reason, but both are weaker than the red versions.</li>
<li><b>JS harness under load:</b>
 <ul>
 <li>classic_perf, dx_page and camera_streams flake under load (camera_streams once exited rc=1 with 5/5 checks passed).</li>
 <li>A timed-out run leaves orphaned fixture servers behind.</li>
 <li><code>test_utilities_ux</code> writes screenshots to <code>/home/bam/io-diagnostics/reports/media/</code>, outside its tree.</li>
 </ul></li>
<li><b>New, seen while recording:</b> the stand-in owner logs <code>runtime_report raised: '&gt;' not supported between instances of 'method' and
'int'</code> for every part. In <code>robot_components/reporting.py</code>, <code>overrun_is_a_problem</code> gets <code>getattr(self, "period")</code>,
which is a method on these parts. Its pages still rendered. Not from this lane.</li>
<li><b><i>Live</i> on the real owner</b> still depends on its robot_components checkout carrying <code>c5cfeb3</code>. It comes with the next deployment.</li>
</ul>
<h3>Needs you</h3>
<p>Nothing.</p>
<h3>Deliberately not done</h3>
<ul>
<li>No real utility run, on hardware or anywhere else, and no real deployment started or stopped. Every press in this report was a dry
run, and the stand-in owner ran under <code>no_device_run.py</code>.</li>
<li>The drivers' robot_drivers pins are not bumped (the catalog still comes from the checkout fallback).</li>
<li>driver_computer's own page encoder copy (<code>pages.py</code>) is not removed. The golden test pins it equal to robot_drivers'.</li>
<li>The verifier's items above were not fixed here. This pass only updates the report.</li>
</ul>

<h2>How the pictures were taken</h2>
<p class="muted">Server: <code>&lt;origin/main cb640fe worktree&gt;/.venv/bin/io-diagnostics serve --plugins &lt;scratch&gt; --port 8960|8961|8962
--no-udev</code>, one port per phase. It used scratch state and config dirs and a private <code>XDG_RUNTIME_DIR</code>, with this machine's real sysfs (read-only).
Phase 1: the stock <code>plugins.d/moteus_servo.toml</code> and a fresh state dir. Phases 2–3: the same file with
<code>owner = "fake_owner:adapter_deployment"</code>. The stand-in ran under
<code>/home/bam/arm_motion_bench/scripts/no_device_run.py</code>, in the same private runtime dir as the server. Phase 3 started from a copy
of phase 2's state dir. Headless Chrome via Playwright: <code>docs/record_pages_utilities.js</code>. Dark
stills pin <code>&lt;html data-theme="dark"&gt;</code>. Menu stills click the header's Utilities ▾. Every server and the stand-in owner were
stopped by PID afterwards. The first version (origin/main 052b94a, ports 8931–8932) is replaced in place.</p>
</main></body></html>"""


def main() -> None:
    page = build()
    has_media = "data:image" in page or "data:video" in page
    out = MAIN / "reports" / ("media" if has_media else "") / f"pages-utilities-{DATE}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page)
    print(f"{out} {out.stat().st_size} bytes")


if __name__ == "__main__":
    main()
