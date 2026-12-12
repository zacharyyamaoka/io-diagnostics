"""Build the handoff report for "a device's page and Utilities come from its contract" (PEP 0018, build contract v1, 2026-12-11):
one self-contained HTML page, verdict first.

    /usr/bin/python3 /home/bam/io-monitor/docs/build_pages_utilities_report.py

Reads the stills, hero clip and the recorder's observed rows from MEDIA (made by docs/record_pages_utilities.js against a real
server started from origin/main 052b94a; how is in the "How the pictures were taken" section below). Writes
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
]

MERGE = [
    ("plugin", "plugin", "the plugin file's own actions (entity.actions)", "1 (wins)"),
    ("ownerless", "owner-free", "registry [[driver.utility]] with needs_owner = false; runs <driver>/.venv/bin/python -I -m <module>", "2"),
    ("live", "live", "the running owner's DESCRIBE params.utilities, read over like_keras", "3"),
    ("cached", "last seen", "the last live list, kept in state/utilities/<driver>/<version>.json", "4"),
    ("standard", "standard", "the contract's own UTILITIES in robot_drivers' contracts.json", "5"),
    ("host", "host", "RobotDx's own: reset_port, start_owner", "6 (last)"),
]

STATES = [
    ("live / last seen / standard", "normal evaluation", "ready, greyed, starts_owner = true; pressing starts the owner, then runs",
     "blocked: no owner answers and no launcher yet"),
    ("owner-free, exclusive", "blocked: needs the device without its owner (systemctl --user stop lk-owner@…)", "ready", "ready"),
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
    return " ".join(f'<span class="chip src-{esc(r["chip"].replace(" ", "-"))}{" down" if r["down"] else ""}">{esc(r["name"])}'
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
    ("Launcher", "makes NOW true", "robot-drivers launch <device>",
     ["called only on a confirmed real run", "dry run starts nothing", "lk-owner@<name> user unit"],
     "robot_drivers · plug-in chat"),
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

<div class="verdict"><b>Plug in an fdcanusb with no owner and RobotDx already shows its CAN-bus page and its Utilities. The Utilities merge the
contract's standard list, the owner's live list (kept as “last seen”), the registry's owner-free list and RobotDx's own. With no owner
they are greyed, and a Start owner button sits on top. Pressing one asks the launcher to start the owner, then runs the utility.</b><br>
On <code>origin/main</code> of 7 repos; io-monitor at <code>052b94a</code> (tests first in <code>ffe688e</code>). <b>Not proved on hardware:</b>
no utility was run for real, and the <i>live</i> source was seen only on the stand-in owner (an IdealServo twin). The real owner's
robot_components checkout predates <code>c5cfeb3</code>.</div>

<div class="found"><span class="tag">FOUND WHILE TAKING THE PICTURES</span> The contract's note <i>“From the contract — no owner attached; values
appear when it runs. Behind it: servo, conveyor.”</i> never shows in the app. <code>contract-page.js</code> builds it in <code>render()</code>,
but the d6 State tab calls <code>render(…, {{note:false}})</code> and draws its note with <code>noteHtml()</code>, which has no registry line
(the State stills below show only “CAN bus page · contract can_bus”). No JS test looks for the line (<code>grep data-cp-registry tests/*.js</code> is empty). The fix is one line in <code>noteHtml</code>; it is listed under <i>Left</i>.</div>

<h2>The hero: owner stopped → Utilities → dry-run Check communication → Start owner's Run page</h2>
<p class="muted">Recorded from the real server (origin/main 052b94a) on this machine's USB tree, right after the stand-in owner stopped. The
captions quote the server's real JSON answers. Every non-dry POST was aborted in the browser, and the page's run step was a no-op, so
nothing was launched ({blocked} real-run posts blocked; the lk-owner@ units on the user manager were the same 5 before and after).</p>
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
<code>starts_owner</code>.</p>
{pair("standard-adapter-utilities-light", "standard-adapter-utilities-dark", "fdcanusb 272813EF · Utilities, no owner, never seen one", rows(standard, "standard-adapter-utilities-light"))}
{pair("standard-adapter-state-light", "standard-adapter-state-dark", "the same adapter · State: the CAN bus page drawn from contracts.json, no values yet", None)}

<h2>2 · The owner is up (stand-in): live utilities, owner-free ones blocked</h2>
<p><b>Stand-in, labelled:</b> <code>tests/fixtures/plugins-component/fake_owner.py</code> served IdealCanBus + two IdealServo boards
(CAN 11, 12) as 272813EF's owner. It ran in a private runtime dir under <code>no_device_run.py</code>, so it opened no device and the
real owner (if any) stayed invisible to this server. The board's five owner-free utilities come from the registry
(<code>driver_moteus.ownerless</code>). They are <i>exclusive</i>, so they are blocked while the owner holds the bus.</p>
{pair("up-board-utilities-light", "up-board-utilities-dark", "CAN 11 (board row) · Utilities: live + owner-free", rows(up, "up-board-utilities-light"))}
{pair("up-adapter-utilities-light", "up-adapter-utilities-dark", "fdcanusb 272813EF · Utilities with its owner up: Start owner is nothing_to_do", rows(up, "up-adapter-utilities-light"))}
<div class="one">{figure("up-board-state-light", "CAN 11 · State: the servo page with the owner's readings")}</div>

<h2>3 · The owner stopped: “last seen”, greyed, Start owner</h2>
<p>The live list was cached in <code>state/utilities/driver_moteus/&lt;version&gt;.json</code>. It is keyed by driver and version,
<b>not by device</b>, so 12038DC8 (port 1-7), which never had an owner here, shows the same <i>last seen</i> list. That adapter is the
belt's. See <i>Left</i>.</p>
{pair("cached-adapter-utilities-light", "cached-adapter-utilities-dark", "fdcanusb 272813EF · Utilities after its owner stopped", rows(cached, "cached-adapter-utilities-light"))}
<div class="one">{figure("cached-adapter2-utilities-light", "fdcanusb 12038DC8 (the belt's adapter) · the same last-seen list", rows(cached, "cached-adapter2-utilities-light"))}</div>

<h2>The merge rule (device_utilities.merge)</h2>
<p>Deduped by <code>name</code>; the first source in this order wins. Inside the owner family the most specific known list wins.
When a live (or else last-seen) list exists, standard names missing from it are dropped (moteus real drops <code>identify</code>).</p>
<table><tr><th>source</th><th>chip</th><th>where it comes from</th><th>precedence</th></tr>{merge_rows}</table>

<h2>The state table</h2>
<table><tr><th>family</th><th>owner up</th><th>owner down, launcher ok</th><th>owner down, no launcher</th></tr>{state_rows}</table>
<p class="muted">A dry run never starts an owner; it answers <code>will_start_owner: true</code>. Only a confirmed real run calls
<code>launcher.ensure</code> → <code>robot-drivers launch &lt;device&gt;</code>. RobotDx issues its own single-use confirm token on
the dry run, and every real run must redeem it (<code>NoDryRun</code> otherwise).</p>

<h2>What landed</h2>
{landed_table()}

<h2>Decision surface</h2>
<h3>Done and proved</h3>
<ul>
<li>Python: lane F's 26 new tests (11 wire + 15 fixes) pass, including the two that use a real like_keras stand-in owner. The full suite is
16 failed / 1508 passed / 9 skipped, against 16 / 1482 / 9 on the pre-lane baseline <code>59c178e</code>. The failure sets are
identical, so there are 0 new reds (re-checked by an independent verifier in a fresh worktree).</li>
<li>JS: <code>test_utilities_owner_down.js</code> 8/8, test_fixed_tabs 25/25, test_contract_pages 36/36, test_utilities_ux 25/25,
test_entity_page 93/93. test_utilities 89/90 fails the same way on the baseline. test_dx_tree_past is a load flake: 7/7 twice when run alone.</li>
<li>Lane E's frozen tests are untouched and green. <code>launcher.device_name</code> agrees with robot_drivers' own on 10 keys.</li>
<li>On this machine (pictures above): the registry page and standard utilities with no owner; live and owner-free sources with the
stand-in owner; last seen after it stopped. Both dry runs returned <code>ok</code> and started nothing.</li>
</ul>
<h3>Decided for you (each undoable)</h3>
<ul>
<li>PEP 0006's “RobotDx never calls launch” is superseded for a person's press. Recorded as robot_drivers PEP 0007 and io-monitor
PEP 0018, quoting your 2026-12-11 approval. Undo: <code>git -C /home/bam/io-monitor revert 052b94a ffe688e</code>.</li>
<li>An owner's <code>reset</code> hides the host's <code>reset</code> on contract rows; the host ladder stays as <code>reset_port</code>.
Undo: flip the precedence in <code>device_utilities.merge</code>.</li>
<li>RobotDx's own confirm token gates every owner, owner-free and start_owner run. It is the only gate for owner-free runs.</li>
<li>Registry pages and merged utilities are on only for the live host; fixture and hand-built hosts are unchanged.</li>
<li>The subscriber prints record <code>action-result</code> (what <code>runner.run_act</code> reads), not the contract's <code>action_result</code>.</li>
<li>The catalog falls back to <code>~/robot_drivers/src/robot_drivers/contracts.json</code> while drivers pin an older robot_drivers.
Undo for the earlier lanes: <code>git revert</code> each sha in the table above in its repo.</li>
</ul>
<h3>Left</h3>
<ul>
<li><b>Registry note invisible</b> (found above): add the “From the contract — no owner attached…” line to <code>noteHtml</code>, with a
test that reads the d6 State tab, not <code>render()</code>. Next, not blocked.</li>
<li><b>The last-seen cache is per driver, not per device.</b> 12038DC8 (the belt's adapter, possibly held by its dora node) offers
<i>last seen</i> utilities with <code>starts_owner</code>. A confirmed press would launch an owner on it, and the launcher's refusal of a
held port is then the only guard. Key the cache by device, or show standard there. Next.</li>
<li>The header Utilities menu (app.js) has no source chip or grey. The lane put them in the d6 Utilities tab only (a contract deviation).</li>
<li>Owner-free servo utilities need board rows. Those exist only after an owner run, and the exclusive utilities are blocked while it
runs, so they need a board picker on the device row (not built).</li>
<li><i>Live</i> on the real owner: the robot_components checkout it runs (<code>b9ce31e</code>) lacks <code>c5cfeb3</code>'s params.utilities.
It comes with the next owner deploy.</li>
<li>The deployed driver_moteus copy has no <code>.venv</code>, so an owner-free run there refuses <code>NotInstalled</code> until deploy builds one.</li>
<li>Test gaps: nothing asserts that <code>--new-id</code> reaches set_id's owner-free argv. Right after a server starts, the first node
read can briefly miss start_owner and the registry page.</li>
</ul>
<h3>Needs you</h3>
<p>Nothing.</p>
<h3>Deliberately not done</h3>
<ul>
<li>No real utility run on hardware: no owner started or stopped, nothing flashed or moved. Every press in this report was a dry run.</li>
<li>The drivers' robot_drivers pins are not bumped, so the catalog comes from the checkout fallback (bumping needs the arm off READY).</li>
<li>driver_computer still has its own page encoder copy (<code>pages.py</code>). robot_drivers' <code>page_json</code> is now the single
encoder, and the golden test pins them equal, but the copy was not removed.</li>
</ul>

<h2>How the pictures were taken</h2>
<p class="muted">Server: <code>uv run --project &lt;origin/main 052b94a worktree&gt; io-diagnostics serve --plugins &lt;scratch&gt; --port 8931|8932
--no-udev</code>. It used scratch state and config dirs and a private <code>XDG_RUNTIME_DIR</code>, with this machine's real sysfs (read-only).
Phase 1: the stock <code>plugins.d/moteus_servo.toml</code> and a fresh state dir. Phases 2–3: the same file with
<code>owner = "fake_owner:adapter_deployment"</code>. Headless Chrome via Playwright: <code>docs/record_pages_utilities.js</code>. Dark
stills pin <code>&lt;html data-theme="dark"&gt;</code>. Every server and the stand-in owner were stopped by PID afterwards.</p>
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
