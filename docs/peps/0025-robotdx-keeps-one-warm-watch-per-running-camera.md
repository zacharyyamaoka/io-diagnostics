---
type: decision
id: "0025"
title: "RobotDx keeps one warm watch per running camera deployment and streams a part's state as it comes (the Foxglove model)"
package: io-monitor
status: accepted
date: 2026-12-11
decided_by: Zach's dispatcher (on Zach's ask), implemented by the foxglove-latency lane
supersedes: "[[0024-a-camera-page-streams-through-a-viewer-window]]"
superseded_by:
related: ["[[0012-robotdx-reaches-a-part-only-through-its-like]]", "[[Decisions/robot_components/0008-a-uvc-camera-publishes-its-own-compressed-mjpeg|robot_components 0008]]", "[[Decisions/driver_obsbot/0006-a-camera-deployment-streams-continuously-while-it-runs|driver_obsbot 0006]]"]
tags: [decision]
---

# 0025 · RobotDx keeps one warm watch per running camera deployment and streams a part's state as it comes (the Foxglove model)

## Context
Zach, 2026-12-11: "I'm expecting the performance here to basically be like looking inside of a Foxglove viewer", and "we're
expecting it to be able to show the state and achieve Foxglove level latency." His acceptance test
(tests/test_acceptance_foxglove_latency.py, fixed thresholds) asks for the first picture or state value <= 500 ms after the
click, capture-to-paint p95 <= 100 ms, >= 90 % of the sensor's fps, and a CAN board's state at >= 10 Hz.

After PEP 0024 (a watch started on the click, the camera switched on by it) the first picture still waited 1.2-5 s: a Python
start, a subscription and the camera's own pipeline start. A 1080p UVC frame was decoded in the driver, sent as 6 MB, scaled and
re-encoded by the watch (16 painted fps, p95 180-290 ms). Nothing pushed a board's state; its page polled a reading the 15 s
diagnose wrote.

## Options
- **Keep PEP 0024 (a watch per look).** Lost: the 500 ms line can never pass; each look pays a cold start.
- **The Foxglove WebSocket (foxglove-sdk, like_keras' data_recorder Foxglove backend A82/A85) as the page's transport.** Not
  taken now: it would replace the page's whole live path, and the measured cost was not the transport (the MJPEG push already
  delivers each frame once) but the hops before it and the decode. It stays the next step if the watch -> file -> host hop has
  to go.
- **The Foxglove model on the existing transport** (taken): a camera deployment streams while it runs (driver_obsbot 0006,
  the D405's switch held on), the host keeps one warm watch per running camera deployment, and the page only subscribes.

## Decision
- **Warm watches** (host.py `_warm_streams`, every 2 s): each stream a plugin's describe declares, whose like_keras deployment
  answers, gets a watch that is kept with no page's beat (`Watch.warm`); one whose deployment went away returns to the page's
  grace. Started with the host.
- **Draw only what someone wants** (like_keras A82, "write only what someone watches"): the host touches `.wanted` in the
  watch's frame folder while a page beats or a client reads its frames (`want_frames`, at most every 0.25 s); the watch keeps
  reading the newest frame but encodes and writes nothing when the file is older than 2 s.
- **The camera's own JPEG** (robot_msgs 0.39 CompressedImage, robot_components CameraComponent.compressed): a part with a
  `compressed` port is read there, and its bytes are written as is (no decode, no re-encode; size from the JPEG header).
- **No unview sentinel**: a watch no longer switches a camera's streams off when it ends.
- **The page decodes at the panel's size** (`createImageBitmap` resizeWidth, never upscaled), and parses the MJPEG stream in
  one pass.
- **A part's state is pushed**: every component declares a query watch; a part that is no camera runs `state_watch`, which
  reads its `current_state` port and prints a reading per new value (at most 30 a second, stamp moved to the host epoch when the
  driver stamps with the monotonic clock). `GET /api/v1/reading/stream` sends each new reading (plotted points after the last)
  as server-sent events; the State tab draws the newest each animation frame and logs `{stream: "state"}` to
  `window.IOLatencyLog`.
- **The SocketCAN interface's row is `net-can0`**, so a board row `can<id>` under a CAN adapter is never the kernel interface.

## Consequences
- A camera's first picture is the next frame after the click (the warm watch already holds it), not a camera start.
- A running camera deployment holds its camera (it streams while it runs): another process that wants the stream stops the
  deployment first (`lk stop <key>`).
- The warm watches cost CPU while nobody looks (each reads its frames; encodes none). Measured in the report.
- Evidence: reports/stream-latency-2026-12-11.html ("Foxglove model" section), tests/test_acceptance_foxglove_latency.py.
