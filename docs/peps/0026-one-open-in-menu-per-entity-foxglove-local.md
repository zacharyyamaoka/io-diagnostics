---
type: decision
id: "0026"
title: "One Open-in menu per entity, Foxglove (local) by default"
package: io-monitor
status: accepted
date: 2026-12-12
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0025-a-component-s-row-opens-its-own-deployment]]", "[[0022-open-in-rerun-starts-the-device-s-own]]", "[[0012-robotdx-reaches-a-part-only-through-its-like]]"]
tags: [decision]
---

# 0026 · One Open-in menu per entity, Foxglove (local) by default

## Context
Zach, 2026-12-12: "can you please make sure we have like a open in rerun button easily avaliable on each page. that button can have
like alittle drop down that gives the option to like open in rerun, rerun (local), foxglove (web) foxglove (local) and ideally it
kinda intellgiently knows which ones to support default can be like foxglove local if its support".

Until then the dx page drew two links, "Open in Rerun ↗" and "Open in Foxglove ↗", both to web viewers; the classic header had only
the deployment-starting "Open in Rerun" button (0022). The desktop apps (Foxglove snap `foxglove-studio`, the native `rerun`) were
reachable only by hand.

## Options
- **Two (or four) separate buttons.** Lost: four controls on every header crowd it, and none says which one is the right one here.
- **Open local apps through the browser's protocol handler** (`foxglove://` link, Foxglove's `openIn=desktop`). Lost as the primary
  path: the browser shows a confirm prompt, and a page cannot tell whether the app is installed. Kept as the Foxglove (local) row's
  fallback when the host finds no binary (the browser may be on another computer that has it).
- **One split button "Open in <target> ▾"** with a menu of the four targets, each enabled only when it can work (the entity's
  recorder streams it, and for a local target the host has the app), the reason in words otherwise. Chosen.

## Decision
`io_diagnostics/web/open-in.js` (`IOOpenIn.targets`, `pick`, `html`) is the one model and drawing, used by the dx page's top bar
(`web/dx/app.js` `drawOpen`, every tab) and the classic header (`web/detail/d6.js`). The main button runs the remembered pick
(localStorage), else the first supported of Foxglove (local) → Foxglove (web) → Rerun (local) → Rerun (web); a fallback row is never
the default. The host reports installed apps (`GET /api/v1/viewers`, `io_diagnostics/viewer_apps.py` `installed`) and opens the
local ones itself (`POST /api/v1/viewers/open {path, target}`, page-only): Foxglove as `foxglove-studio foxglove://open?ds=...`
detached, Rerun through `rerun_open.open_viewer` (`rerun --connect <gRPC>`). The address always comes from the host's own node for
that row, never from the page. A Foxglove link carries `layoutId=<uuid>` when robot_component_viz's publisher saved the row's
layout in the org (`component_viewers.layout_id`, map keyed by the layout file's realpath).

## Consequences
- Opening a viewer never starts or stops a deployment (the classic "Open in Rerun" deployment button of 0022 keeps its behaviour).
- On a computer with Foxglove installed, one click on any streamed entity opens the desktop app on its server (a running single
  instance takes the link).
- Disabled targets stay drawn with their reason, so the feature never disappears.
- Evidence: `tests/test_open_in_model.js`, `tests/test_viewer_apps.py`, `tests/test_dx_open_in_menu.js` (screenshots in
  `reports/media/open-in-menu-2026-12-12/`).
