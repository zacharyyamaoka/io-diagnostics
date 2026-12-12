---
type: decision
id: "0025"
title: "A component's row opens its own deployment's data recorder, read from the deployment's datasheet"
package: io-monitor
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0012-robotdx-reaches-a-part-only-through-its-like]]", "[[0022-open-in-rerun-starts-the-device-s-own]]", "[[0015-robotdx-reads-the-driver-registry-from-robot-driver]]"]
tags: [decision]
---

# 0025 · A component's row opens its own deployment's data recorder, read from the deployment's datasheet

## Context
Zach, 2026-12-11 (via the dispatcher): every like_keras component has a standard view (robot_component_viz: tabs Overview, State,
Config, Logs, Dx), streamed by starting a DataRecorder on the like_keras deployment; RobotDx's "Open in Rerun / Open in Foxglove" per
device should land on THAT component's view, not the whole cell. like_keras A87 makes a running deployment advertise its recorder in
its datasheet (`recorder.backends`) and adds `lk start <device> --record rerun,foxglove`.

## Options
- **Read the deployment's datasheet over its attach socket (chosen).** HELLO + DESCRIBE, stdlib, cached 2 s; the deployment is the one
  source of truth for where it streams, and RobotDx still reaches the part only through like_keras (PEP 0012).
- Keep the recorder's discovery doc (`rerun_links.py`): a separate always-on recorder process writes it; it knows devices, not a
  deployment's components, and is not what `--record` starts. Kept for non-component rows.
- Start a view process per press (`rerun_open.py`, PEP 0022): a second recorder beside the deployment's own; Rerun only, native only.
  Kept for the classic page's press; the dx header links the deployment's own recorder.

## Decision
`io_diagnostics/component_viewers.py` (`Sheets.of`, `answers`) answers a row under a USB device whose like_keras deployment answers
(or that a registry driver claims), and `Host.component_viewers` hands it to `rerun_links.attach_tree` / `attach_node` (`component=`),
so the same `rerun` / `foxglove` fields carry the deployment's own links, the row's `component`, its Rerun `tab` and Foxglove `layout`
file; without a recorder or a deployment, `absent` plus the one-line `lk start ... --record rerun,foxglove`.

## Consequences
- No URL picks a Rerun blueprint tab (measured: a `#selection=` fragment leaves the active tab), so the page names the tab to click;
  Foxglove takes no layout by URL, so the page shows the layout file to import.
- A device's env must have rerun-sdk + foxglove-sdk (like_keras' `rerun` / `foxglove` extras) and robot_component_viz importable
  (record.toml's `pythonpath`) for `--record` to start; `lk` refuses otherwise, naming why.
- Proof: `tests/test_component_viewers.py` (11, red first in 416394c), `tests/test_dx_component_viewers.js` via
  `tools/prove_component_viewers.sh` (16/16 on the real page, Rerun on the can1 tab in Chrome on Xvfb, a raw Foxglove client read can1).
