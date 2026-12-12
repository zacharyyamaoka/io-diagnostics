---
type: decision
id: "0022"
title: "Open in Rerun starts the device's own view on demand: its deployment, a like_keras data-recorder view with a per-type layout, and the native viewer"
package: io-monitor
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0019-robotdx-starts-and-stops-a-device-s-owner]]", "[[0015-robotdx-reads-the-driver-registry-from-robot-driver]]", "[[0012-robotdx-reaches-a-part-only-through-its-like]]", "[[Decisions/driver_realsense/0005-the-realsense-depth-stream-switches-live-depth-off|driver_realsense 0005]]"]
tags: [decision]
---

# 0022 · Open in Rerun starts the device's own view on demand: its deployment, a like_keras data-recorder view with a per-type layout, and the native viewer

## Context

Zach, 2026-12-11: "we should have basically that option to be like, open this driver or whatever it is within rerun ... we used
to have that button, and that should show like the standard viewer basically for it, where we can see ... we basically had these
views within there that we were trying to make."

What existed: `rerun_links.py` (58130df, 2026-11-13) read a discovery doc that data_recorder writes when it runs with
`rigs/bam_arm.toml`. With no bam_arm recorder running, most rows said "Recorder not running" or "Not in the recorder's device
list". Every listed device opened the same cell URL ("Rerun 0.40's web viewer has no stable link that selects an entity"), and
the list was one rig's config, not what is plugged in.

Constraints in force: main code never calls `rr.log` and Rerun stays a backend behind the data recorder (Zach, 2026-12-04);
devices start through the like_keras CLI (`lk start`, PEP 0019); RobotDx imports no like_keras or driver code (0015); Rerun opens
native (`rerun --connect`, robot-sdk rule); one stock viewer per data type, grown and not forked.

## Options

1. **On demand, from the device's own deployment** (chosen). A press ensures the deployment (`launcher.ensure` -> `lk start`),
   starts one view process per (deployment, part) in like_keras' env (`lk.attach` + `DataRecorder(Rerun(layout="device"))`) and
   runs `rerun --connect` on it. The layout follows the port types: a picture becomes a Spatial2DView, depth with a CameraInfo a
   Spatial3DView point cloud, and each field of the state a TimeSeriesView.
2. **Keep the recorder's discovery doc and make the bam_arm recorder always run.** Lost: it is one rig's list, so a device
   plugged in today is absent until someone edits a TOML, and every link still lands on the cell view.
3. **RobotDx logs to Rerun itself** (the archived `bridges/rerun_bridge.py`, 316847a). Lost: main code would call `rr.log`, and
   RobotDx would import rerun.
4. **A per-device-type blueprint table in RobotDx** (D405 -> these panels, moteus -> those). Lost: a hand-kept list per type.
   The port types already say what to draw, and the same layout then serves any like_keras deployment.
5. **The web viewer in a browser tab.** Kept only as the fallback (`web_url`). Native is Zach's standing preference and keeps
   its own window. The web form is what the headless checks screenshot.

## Decision

- `io_diagnostics/rerun_open.py` (`open_row`, `Views`, `open_viewer`) owns the press. `POST /api/v1/deployments/rerun {path}`
  calls it. A CAN board's row (`.../can/<id>`) focuses its bus's view on `can<id>`.
- `io_diagnostics/rerun_device_view.py` is the view process. It runs in `~/like_keras/.venv` and imports no rerun; it chooses
  only the backend. It also keeps pictures coming from an idle camera:
  - a plug-in RealSense (`color_enabled` False, driver_realsense 0005) gets one `set_config` to stream, and the view puts it back
    to idle when it closes;
  - a camera that cannot switch (OBSBOT, UVC webcam) gets back-to-back "identify" snapshots;
  - a camera that already streams is not asked anything.
  It exits when the host's end of its stdin closes.
- like_keras (`rerun_view.py`, `data_recorder.Rerun(layout=, focus=)`) grew the stock backend: images and depth by message
  fields, a Pinhole from a CameraInfo, the device layout, and focus on one part. `attach.py` now skips a value it cannot decode
  instead of losing every port.
- The header's Open in Rerun button lives in `web/detail/owner-buttons.js` beside Start / Detach. The palette's device entries
  post the same press. The discovery-doc link is gone from the header; the palette's cell entry still reads it.

## Consequences

- Any device whose deployment `lk start` can run has a view the first time it is pressed, with nothing to edit.
- A device another process holds (the belt's fdcanusb, held by the netbelt dora node) shows the button disabled, with that
  process's why.
- The point cloud needs a CameraInfo the viewer can decode. Deployments started before robot_msgs reshaped `CameraInfo.k` send a
  flat `k`. The view skips it and draws pictures without the cloud until that deployment restarts.
- Viewer memory grows while a view stays open: colour is JPEG'd, and one view is kept per device.
- Evidence: `tests/test_rerun_open.py`, `tests/test_rerun_link_page.js`, `tests/test_owner_buttons.js`, the opt-in
  `tests/test_open_in_rerun_hardware.py` on the real D405, Tiny 4K, PIXY and fdcanusb boards, like_keras
  `tests/test_rerun_device_view.py`; report `reports/open-in-rerun-2026-12-11.html`.
