#!/usr/bin/env python3
"""Build the State / Configuration proposals gallery (babble round, 2026-12-11).

Spec -> babble deck gallery at /home/bam/io-monitor/reports/state-config-proposals-2026-12-11.html.
Stills come from docs/record_state_config.js; the live prototypes are prototypes/state-config-2026-12-11/v*.html.
Criteria and gates were written down before any variant existed; scores are the AI's judgement from what ran.
Run: python3 ~/io-monitor/docs/build_state_config_report.py
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REPORTS = Path("/home/bam/io-monitor/reports")
OUT = REPORTS / "state-config-proposals-2026-12-11.html"
SPEC = REPORTS / "media" / "state-config-2026-12-11" / "gallery-spec.json"
GALLERY = Path.home() / ".claude-jidoka" / "skills" / "babble" / "scripts" / "gallery.py"
MEDIA = "media/state-config-2026-12-11"
PROTO = "../prototypes/state-config-2026-12-11"


def still(vid, step, mode="light"):
    return f'<img src="{MEDIA}/{vid}-step{step}-{mode}.png" alt="{vid} step {step} ({mode})">'


def stack(vid, labels):
    # WHY a stack of stills: the deck's stepper sets data-story-state on the preview; CSS shows that step's real shot.
    css = ".st{display:none;width:100%;height:auto}.st.s1{display:block}" + "".join(
        f"[data-story-state=s{i}] .st{{display:none}}[data-story-state=s{i}] .st.s{i}{{display:block}}" for i in range(1, len(labels) + 1))
    imgs = "".join(f'<img class="st s{i + 1}" src="{MEDIA}/{vid}-step{i + 1}-light.png" alt="{vid} step {i + 1}: {lab}">'
                   for i, lab in enumerate(labels))
    return f"<style>{css}</style><div style=\"width:1280px\">{imgs}</div>"


def live(file):
    return (f'<iframe src="{PROTO}/{file}?mode=dark" title="live prototype" loading="lazy" '
            f'style="width:1280px;height:800px;border:0;display:block;background:#09090b"></iframe>')


REQ = [
    ("fr1", "One standard page for any part", 25,
     "Zach: 'to avoid having to custom roll new things for each custom thing ... very, very standard'.",
     "Renders any driver's dot-named state/config records with no per-driver layout.",
     {"1": "Needs per-driver panels", "3": "Generic, but leans on name heuristics or one driver's vocabulary", "5": "Purely from the records' own fields"}),
    ("fr2", "Find any of 2116 settings fast", 20,
     "'there's like a lot of configurations ... a big flat listing can be quite annoying'; a moteus has 2116 keys.",
     "A nested model, search, and a known key reached in a few actions; stays fast at 1000+ rows.",
     {"1": "Flat list", "3": "Tree, but long folders are slow or paged", "5": "Tree + search + jump, virtualised"}),
    ("fr3", "Live vs restart is obvious", 15,
     "'split between configurations that can be set live versus those that require like a reset ... the hardware can define'.",
     "Before an edit you can tell when it takes effect; pending restart changes are counted with a way to apply them.",
     {"1": "Not shown", "3": "A per-row mark only", "5": "The split structures the page and the pending state is explicit"}),
    ("fr4", "Now, trend, bigger graph", 20,
     "'what is the current state? ... trend lines ... a little spark line ... click to turn it into a bigger graph'.",
     "Every numeric value shows now + sparkline; any one becomes a big chart in one click.",
     {"1": "Values only", "3": "Sparklines, big graph elsewhere / one at a time", "5": "Sparklines + big graph in one click, values compared"}),
    ("fr5", "Developer density, like tview", 10,
     "'that's like a very kind of developer view, which is kind of what we want there on state'.",
     "Dense, scannable, keyboard-able; a tview user feels at home.",
     {"1": "Consumer-style cards", "3": "Readable but sparse", "5": "tview-grade density and moves"}),
    ("fr6", "Calm, fits the fixed five-tab page", 10,
     "Calm UI rule: one answer first, detail on demand; PEP 0017 fixed tabs.",
     "One answer first, no flicker, no permanent noise on 2000 rows.",
     {"1": "Busy, jumpy", "3": "Some always-on noise", "5": "One answer, detail on demand"}),
]
GATES = [("g1", "No per-driver layout code", "grep for moteus key names in each variant: 0 hits (one comment in V5)"),
         ("g2", "Writes only through the edit session", "every write calls SC.setConfig; safety keys confirm first"),
         ("g3", "No console errors, no sideways scroll at 1280x800", "CDP recorder: 50 shots, 0 errors, overflowX 0")]

V = [
    dict(id="v1", file="v1-tview.html", name="tview workbench", accent="#2563eb",
         thesis="moteus tview made standard: a channel tree on the left, a plot pane on the right you add values to.",
         best="You are debugging a board and want to compare a few signals on one time axis, the way tview does it.",
         loses="A non-developer opens it: two panes and a pill on every config row are a lot.",
         dec=[("State", "Tree + value + sparkline; click/right-click/+ adds the value to an overlay plot (Overlay/Stack, 10/60/120 s)."),
              ("Config", "Same tree; ⚡/↻ pill per row, chips All/Live/Restart/Not default; right pane = setting inspector."),
              ("Edit", "Double-click a value; a bottom strip counts unsaved / waiting-for-restart with Revert/Save/Restart.")],
         keep=["plot pane you add values to (overlay)", "folder rows that roll up changed / live / restart counts", "Restart dialog naming what is lost"],
         steps=["Live channels", "Plot to compare", "Nested config", "Inspect a setting", "Edit + restart"],
         s=dict(fr1=(5, "Pure SC.tree + record fields; no names matched."), fr2=(5, "Virtualised tree (55 DOM rows at a 1024-key folder), search, chips, folder roll-ups."),
                fr3=(3, "A ⚡ live / ↻ restart pill on every row and a chip; the split is a filter, not the structure; 2040 'live' pills are noise."),
                fr4=(5, "Sparkline column + click-to-plot several series on one axis, legend with now and min…max."),
                fr5=(5, "Closest to tview: tree + plot, right-click to plot."), fr6=(4, "One answer line on top; two panes is busier than one."))),
    dict(id="v2", file="v2-unfold.html", name="Folder list, unfold in place", accent="#059669",
         thesis="One calm column (today's d6 page grown up): sparklines on every row, a big chart unfolds under the row you click; config split into Applies live / Applies after a restart.",
         best="Most visits: glance at state, open one trend, change one setting without losing your place.",
         loses="You want to overlay two signals on one axis (charts are one value each).",
         dec=[("State", "Folders as headings, ☆ pin to a Pinned block, a 200 px chart unfolds in place (10/60/120 s, min/max/mean/now)."),
              ("Config", "Two top-level trees: Applies live (2040) then Applies after a restart (76); folder badges ● unsaved ↻ pending ⚠ ≠expected."),
              ("Edit", "Click value, Enter; safety key = inline confirm strip; sticky bar only while something is pending.")],
         keep=["live / restart as two top-level sections", "array folders show min…max on the folded row", "inline safety confirm strip"],
         steps=["Live values", "Unfold a chart", "Config tree", "≠ expected", "Edit & save"],
         s=dict(fr1=(5, "Generic; the array-folder outline works for any numbered children."), fr2=(4, "Folded trees + search, but 1000-row folders page 100 at a time instead of virtualising."),
                fr3=(5, "The split IS the page structure; the pending bar counts unsaved vs waiting for restart."),
                fr4=(5, "Sparkline on every row, one click unfolds the big chart in place; several open at once."),
                fr5=(3, "Readable, roomy rows; less dense than tview."), fr6=(5, "One column, one answer line, bar only when pending."))),
    dict(id="v3", file="v3-columns.html", name="Miller columns", accent="#7c3aed",
         thesis="Finder columns: each folder level is a column, the last column is a rich inspector (big chart for state, editor for config).",
         best="You know roughly where a key lives and walk down to it; or want every value of one group at a glance (tile overview).",
         loses="You want to see values from different folders side by side; deep paths eat horizontal space.",
         dec=[("Navigation", "Columns per level, path bar with crumbs + Copy + go-to-path with prefix suggestions; arrow keys."),
              ("State", "Folder → sparkline tile overview of all its values; value → big chart, limits, meanings."),
              ("Config", "Chips All/Live/Restart/Not default/Not saved narrow every column; inspector explains when it applies.")],
         keep=["path bar with go-to-path + Copy", "folder overview as sparkline tiles", "Restart guard: 'Save, then restart'"],
         steps=["Group overview", "Big graph", "Go to path", "Restart-only key", "Safety confirm"],
         s=dict(fr1=(5, "Generic columns from SC.tree."), fr2=(5, "Virtualised columns + typed path jump; any key in 3-4 clicks."),
                fr3=(4, "Restart chip + plain-words inspector; not structural."), fr4=(4, "Big chart in the inspector and a group tile view; no overlay, graph away from the row."),
                fr5=(3, "Finder-like, not tview-like; values truncated in narrow columns."), fr6=(3, "Three columns + inspector + chips is heavy chrome."))),
    dict(id="v4", file="v4-changes-first.html", name="Changes first", accent="#d97706",
         thesis="Exception-first: lead with what is beyond limits, then what is moving, and the 102 settings off default split into live / restart lanes; the full tree is folded underneath.",
         best="A quick health look or reviewing how this board differs from stock.",
         loses="Developer debugging: rows move between blocks as they start/stop moving; steady values lose their sparklines.",
         dec=[("State", "Beyond limits → Moving (cards with sparklines, click to widen) → Steady (folded tree)."),
              ("Config", "'Not at default' as two lanes: Applies live | Needs a restart; then All settings (2116) folded."),
              ("Edit", "Waiting bar with three states: unsaved · saved but waiting for a restart · all saved.")],
         keep=["'not at default' review in two lanes", "three-state Waiting bar", "Moving vs Steady split"],
         steps=["Exceptions first", "Enlarge a trend", "Steady tree", "Live vs restart", "Search all"],
         s=dict(fr1=(4, "Fault flags found by name matching (fault/error/trip): needs a contract field."), fr2=(4, "Diff-first + folded tree with 100-row paging."),
                fr3=(4, "Two lanes, but only for changed settings; the full tree has counts only."), fr4=(4, "Cards unfold to a chart; steady rows have no sparkline."),
                fr5=(2, "Cards, not a developer table."), fr6=(3, "One answer first, but rows hop between blocks."))),
    dict(id="v5", file="v5-inspector.html", name="Object inspector + command line", accent="#db2777",
         thesis="Browser-devtools style: one indented object tree, a keyboard command line that also speaks tview's 'conf set', and a Watch list of pinned values with charts.",
         best="Keyboard-heavy developer sessions; scripting-minded users who already know the key names.",
         loses="Mouse-first or occasional users: the command line and three regions are a lot to learn.",
         dec=[("State", "Object tree with type-coloured values, chart in place on →, Watch panel (W) with charts, kept across reloads."),
              ("Config", "Same tree; only restart keys carry ↻; inspector + pending list; banner when changes wait."),
              ("Command", "Fuzzy 'pid kp' search, conf set/get/write, key=value on selection, Tab completes.")],
         keep=["Watch list that survives reload", "fuzzy dot-segment search", "only restart keys marked (calmer than marking 2040 live)"],
         steps=["Object tree", "Chart in place", "Watch list", "Fuzzy search", "conf set"],
         s=dict(fr1=(4, "Generic tree; but 'conf set' syntax is one driver's console vocabulary."), fr2=(5, "Virtualised tree (48 DOM rows), fuzzy search, keyboard."),
                fr3=(4, "Marks only the 76 restart keys + banner; not structural."), fr4=(5, "Sparkline, chart in place, Watch list with charts."),
                fr5=(4, "Devtools-grade density and keys."), fr6=(3, "Command line + banner + inspector = a lot of chrome."))),
]


def total(v):
    return round(sum(w * v["s"][i][0] / 5 for i, _, w, *_ in REQ), 1)


def spec():
    variants = []
    for v in V:
        n = int(v["id"][1])
        variants.append({
            "id": v["id"], "name": v["name"], "thesis": v["thesis"], "accent": v["accent"],
            "bestWhen": v["best"], "losesWhen": v["loses"],
            "decisions": [{"label": a, "value": b} for a, b in v["dec"]], "keepParts": v["keep"],
            "proof": ["Built on the real 2116-key c1 dump; 0 console errors and 0 sideways scroll in 10 recorded shots (CDP).",
                      "Every walkthrough step recorded light + dark at 1280x800."],
            "scores": {k: {"score": s, "evidence": e, "confidence": "medium"} for k, (s, e) in v["s"].items()},
            "gateResults": {g: {"pass": True, "evidence": ev} for g, _, ev in GATES},
            "previewLabel": "Step 1 · " + v["steps"][0],
            "preview": stack(v["id"], v["steps"]),
            "story": {"title": "The five recorded steps (open the live prototype below to do them yourself)",
                      "steps": [{"label": lab, "caption": f"Step {i + 1} of the variant's own walkthrough, recorded at 1280x800.",
                                 "state": f"s{i + 1}"} for i, lab in enumerate(v["steps"])]},
            "media": [{"label": "Live prototype (click it, the walkthrough bar is at the bottom)",
                       "caption": "The real prototype running at 10 Hz on the shared fixture. Both tabs work.", "html": live(v["file"])}]
                     + [{"label": f"{i + 1} · {lab} · dark", "caption": "Same step, dark mode.", "html": still(v["id"], i + 1, "dark")}
                        for i, lab in enumerate(v["steps"]) if i in (0, 2)],
        })
    ranked = sorted(V, key=total, reverse=True)
    return {
        "schemaVersion": 3,
        "title": "State + Configuration pages: five proposals",
        "kicker": "io-monitor · /babble 5 · 2026-12-11",
        "brief": "A standard State tab (current value, sparkline, bigger graph, tview-dense) and a standard Configuration tab "
                 "(nested tree for 2116 settings, split by live vs needs-a-restart as the hardware declares) for every part.",
        "count": 5, "defaultId": "v1",
        "defaultWhy": f"Co-leaders: V1 tview workbench {total(V[0])} and V2 unfold in place {total(V[1])}. Recommended splice: "
                      "V1's State (tree + plot pane you add values to, your tview ask) with V2's Configuration (Applies live / "
                      "Applies after a restart as the page's two sections), plus V3's go-to-path and V5's fuzzy search.",
        "decisionHinge": "Developer density vs calm. Give 'Developer density' 0 weight and V2 wins alone; give 'Live vs restart' 0 and V1 wins alone. The splice takes each one's winning tab.",
        "invariants": ["Same part (moteus-c1 CAN 14), same 2116-key config dump, same 144 state fields.",
                       "The page's fixed five tabs (PEP 0017); only State and Configuration change.",
                       "Writes go through the edit session (unsaved, waiting for restart, safety confirm)."],
        "boundary": "Standalone prototypes on a recorded fixture: real config dump, synthetic state values, live-vs-restart list and defaults simulated. NOT in the RobotDx app yet.",
        "axes": [{"name": "State: where the bigger graph lives", "values": ["plot pane, overlay (V1)", "unfold under the row (V2)", "inspector column (V3)", "widened card (V4)", "Watch panel (V5)"]},
                 {"name": "Config: how live vs restart shows", "values": ["pill per row + chip (V1)", "two top-level sections (V2)", "filter chip + inspector words (V3)", "two lanes of changed keys (V4)", "only restart keys marked + banner (V5)"]},
                 {"name": "Navigation", "values": ["tree + filter (V1)", "folded folder list (V2)", "Miller columns + path (V3)", "diff first, tree below (V4)", "object tree + command line (V5)"]}],
        "requirements": [{"id": i, "name": n, "weight": w, "why": why, "passCondition": pc, "anchors": a} for i, n, w, why, pc, a in REQ],
        "hardGates": [{"id": g, "name": n, "why": ev} for g, n, ev in GATES],
        "variants": variants,
        "ranking": [v["id"] for v in ranked],
    }


def main():
    data = spec()
    SPEC.parent.mkdir(parents=True, exist_ok=True)
    SPEC.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    for v in V:
        print(v["id"], v["name"], total(v))
    subprocess.run(["python3", str(GALLERY), "build", "--spec", str(SPEC), "--output", str(OUT)], check=True)
    subprocess.run(["python3", str(GALLERY), "check", "--input", str(OUT), "--strict"], check=False)


if __name__ == "__main__":
    main()
