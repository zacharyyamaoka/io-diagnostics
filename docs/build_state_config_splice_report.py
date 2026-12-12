#!/usr/bin/env python3
"""Build the State / Configuration splice report (d7, docs/peps/0023) from the headless captures.

Reads reports/media/state-config-splice-2026-12-11/*.png (written by tests/test_state_config_splice.js) and writes one
self-contained page, reports/media/state-config-splice-2026-12-11.html (images inlined, so it lives under the ignored media/).
Run: python3 ~/io-monitor/docs/build_state_config_splice_report.py
"""
import base64
import html
from pathlib import Path

REPORTS = Path("/home/bam/io-monitor/reports")
MEDIA = REPORTS / "media" / "state-config-splice-2026-12-11"
OUT = REPORTS / "media" / "state-config-splice-2026-12-11.html"

HERO = [  # the primary flow, one still per step (a stepped hero: no screen recording was made)
    ("state", "1 · State: every field of the reading as a tree, value + unit + sparkline; + plots it"),
    ("state-plot-2-series", "2 · Two fields plotted on the right; Overlay or Stack, window, pause"),
    ("config-sections", "3 · Configuration: 2117 settings in two folder trees, Applies live / Applies after a restart"),
    ("config-edit-pending", "4 · An edit: inline value, a bar appears only while something is pending"),
]
GALLERY = [
    ("config-start-edit-light", "Starting an edit session (token + gates, the board named)"),
    ("config-unfolded-dark", "Unfold all on 2117 settings (painted in 179 ms)"),
    ("twin-state-light", "Real driver path: driver_moteus firmware twin through its like_keras component, State"),
    ("twin-config-light", "Same twin, Configuration: it declares 3 settings, all live, so the restart section says so"),
]


def img(name: str) -> str:
    if not (MEDIA / f"{name}.png").exists():  # not every state was captured in both modes
        name = name.replace("-dark", "-light")
    return "data:image/png;base64," + base64.b64encode((MEDIA / f"{name}.png").read_bytes()).decode()


def figure(name: str, caption: str) -> str:
    return f'<figure><img src="{img(name)}" alt="{html.escape(caption)}"><figcaption>{html.escape(caption)}</figcaption></figure>'


hero_steps = "".join(
    f'<div class="step{" on" if i == 0 else ""}">'
    f'<img src="{img(n + "-light")}" alt="">'
    f"<p>{html.escape(c)}</p></div>"
    for i, (n, c) in enumerate(HERO)
)
chips = "".join(f'<button data-i="{i}"{" class=on" if i == 0 else ""}>{i + 1}</button>' for i in range(len(HERO)))

page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>State + Configuration splice</title><style>
:root{{--bg:#fafafa;--fg:#09090b;--mu:#71717a;--bd:#e4e4e7;--card:#fff;--ok:#16a34a;--warn:#b45309}}
@media (prefers-color-scheme:dark){{:root{{--bg:#09090b;--fg:#fafafa;--mu:#a1a1aa;--bd:#27272a;--card:#18181b;--ok:#22c55e;--warn:#f59e0b}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 Inter,system-ui,sans-serif}}
main{{max-width:1320px;margin:0 auto;padding:24px 16px 64px}}h1{{font-size:24px;margin:0 0 4px}}h2{{font-size:18px;margin:32px 0 8px}}
.verdict{{font-size:16px;margin:6px 0 18px}}.mu{{color:var(--mu)}}code{{font:13px ui-monospace,monospace}}
img{{max-width:100%;display:block;border:1px solid var(--bd);border-radius:8px}}
.hero .step{{display:none}}.hero .step.on{{display:block}}.hero p{{margin:8px 0}}
.chips{{display:flex;gap:6px;margin:8px 0}}.chips button{{border:1px solid var(--bd);background:var(--card);color:var(--fg);border-radius:999px;padding:2px 12px;cursor:pointer}}
.chips button.on{{background:var(--fg);color:var(--bg)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,560px),1fr));gap:16px}}figure{{margin:0}}figcaption{{color:var(--mu);font-size:13px;margin-top:6px}}
ul{{padding-left:20px}}li{{margin:3px 0}}.ok{{color:var(--ok)}}.warn{{color:var(--warn)}}
</style></head><body><main>
<h1>State + Configuration as a tree</h1>
<p class="verdict"><b>RobotDx's State and Configuration tabs are now a tree plus a plot (State) and two folder trees, Applies live / Applies after a restart (Configuration)</b>,
the default page layout d7, on io-monitor <code>main @ f4e97c6</code>. The old layout (d6) is one click away in the bottom-right Prototype picker. Decision record: <code>docs/peps/0023</code>.</p>

<h2>The flow</h2>
<div class="hero">{hero_steps}<div class="chips">{chips}</div></div>
<p class="mu">Stills from the real app at 1280×800 (fixture: the real c1 dump, 2116 keys; the live/restart rule there is a fixture stand-in for the driver's declaration). Light stills here; dark ones sit beside them in reports/media/state-config-splice-2026-12-11/ (kept out to stay under the desktop preview's size limit).</p>

<h2>Done and proved</h2>
<ul>
<li class="ok">tests/test_state_config_splice.js 36/36 on a real Host + page: section counts from <code>applies</code>, missing <code>applies</code> → live, sparkline toggle, 2 series overlay → stack, pause, plot split drag kept across reload, fuzzy search + go-to-path, Unfold all 2117 rows in 179 ms, inline edit + pending bar + safety confirm + Activity events + Revert all, d6 still selectable, 0 console errors and no horizontal scroll light and dark. Re-run by me after rebasing onto origin/main: 36/36.</li>
<li class="ok">tests/test_state_config_model.js 26/26; pytest test_state_config + test_component_plugin 56 passed.</li>
<li class="ok">d6's own suites pinned to d6 with no assertion changed: fixed_tabs 25/25, contract_pages 36/36 (re-run after rebase); charts, instant_pages, conveyor, fivebar, pendulum, composition, three_parts green in the builder's sweep.</li>
<li>Contract: optional <code>applies</code> on a config record (<code>"live"</code>|<code>"restart"</code>, absent = live), docs/state-config-v1.md §8. A like_keras component's <code>current_config.header.meta["apply"]</code> tiers map onto it (<code>fixed</code> reads as restart).</li>
</ul>

<h2>More states</h2>
<div class="grid">{"".join(figure(n, c) for n, c in GALLERY)}</div>

<h2>Decided for you</h2>
<ul>
<li>Shipped the splice (V1 State + V2 Configuration, V3 go-to-path, V5 fuzzy search) as the default. Undo: <code>git revert f4e97c6</code>, or pick d6 in the Prototype picker.</li>
<li>Renumbered its decision record to 0023: origin had taken 0022 for Open in Rerun meanwhile.</li>
</ul>

<h2>Left</h2>
<ul>
<li class="warn"><b>Driver change (next, not blocked):</b> driver_moteus' component publishes only 3 settings, all live, so on a real servo the restart section is empty. It should publish its full <code>conf enumerate</code> and declare boot-time keys as <code>restart</code> in <code>meta["apply"]</code>: <code>id.*</code>, <code>can.*</code>, <code>clock.*</code>, <code>servo.pwm_rate_hz</code>, <code>servo.adc_*_cycles</code>, <code>aux*.pins.*.mode</code>, encoder <code>sources.*.type</code>, <code>drv8323_conf.*</code>.</li>
<li>Component settings are read-only on the page: no component write path is wired into the edit session yet.</li>
<li>"Saved but not yet restarted" can't be shown: the record has value vs stored only.</li>
<li>Lost in d7: the c6 chart helper (enlarge a sparkline, pin to Dashboard) is d6-only.</li>
<li>Cosmetic: the Notes cell of a pending restart row clips "runs after Save and a…".</li>
<li>Flaky under load (pass on rerun, not proven either way): test_entity_page camera fps check, test_camera_streams_page timeout.</li>
</ul>
</main><script>
const steps=[...document.querySelectorAll('.hero .step')],chips=[...document.querySelectorAll('.chips button')];
chips.forEach(b=>b.onclick=()=>{{steps.forEach((s,i)=>s.classList.toggle('on',i==b.dataset.i));chips.forEach(c=>c.classList.toggle('on',c===b));}});
</script></body></html>"""
OUT.write_text(page)
print(OUT, f"{OUT.stat().st_size / 1e6:.2f} MB")
