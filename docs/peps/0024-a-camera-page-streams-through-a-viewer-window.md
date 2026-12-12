---
type: decision
id: "0024"
title: "A camera page streams while it looks, through the part's stream switch or viewer window, instead of polling snapshots"
package: io-monitor
status: superseded
date: 2026-12-11
decided_by: agent (stream-latency lane), on Zach's ask
supersedes:
superseded_by: "[[0025-robotdx-keeps-one-warm-watch-per-running-camera]]"
related: ["[[0012-robotdx-reaches-a-part-only-through-its-like]]"]
tags: [decision]
---

# 0024 · A camera page streams while it looks, through the part's stream switch or viewer window, instead of polling snapshots

## Context
Zach, 2026-12-11: "it takes a really long time for the stream to basically show up ... when I go on the RealSense 405 depth
camera, the performance is also terrible. I'm expecting the performance here to basically be like looking inside of a Foxglove
viewer", and "we're expecting it to be able to show the state and achieve Foxglove level latency."

Measured on the real D405 (origin/main 692813f, tests/test_acceptance_foxglove_latency.py red): first picture 3.8-8.6 s after the
click, 0.2-0.5 pictures a second. Each picture was a whole cold start: the watch asked `identify` every 2 s, and the idle part
opened a pipeline, let exposure settle 1 s, kept one frameset and stopped. The OBSBOT and the PIXY did the same (five warm-up
frames per picture). Plug-in deployments stay idle until a viewer asks (robot_drivers PEP 0006); RobotDx reaches a part only
through its component (PEP 0012).

## Options
- **Keep polling snapshots, faster.** Lost: every picture still pays a pipeline start (0.8-2 s on the D405).
- **The deployment streams all the time** (what a Foxglove viewer assumes: the ROS node already publishes). Fastest first
  picture, but against PEP 0006 ("idle unless a viewer asks"): it holds the camera nodes the rack recorder refuses to start
  beside, and burns USB and CPU with nobody looking. Zach's call, not taken here.
- **A viewer window** (taken for parts without a switch): `identify` keeps the part's stream open for a few seconds after
  each ask; the watch subscribes once and asks again every second; every frameset the camera gives rides the component's ports.
- **The part's own stream switch** (taken where it exists): set_config color/depth enabled, landed in driver_realsense the
  same afternoon. It has no lease, so RobotDx's sentinel switches it off.
- **Foxglove's own WebSocket protocol / foxglove-sdk in the browser.** Not taken now: the transport was not the bottleneck
  (the MJPEG push stream already delivers each frame once); the hops before it were. It stays the natural next step if the
  file + stdout hop between the watch and the host is removed.

## Decision
While a page looks, RobotDx's watch (`plugins/component_subscriber.py` `view`, `watch`) subscribes ONCE to the camera's
deployment and keeps it streaming by what the part offers:
- **a stream switch** (`has_switch`: its current_config's `apply` tiers name `color_enabled` live or restart; driver_realsense
  9d10fd2, PEP 0005 there): one `set_config(color_enabled=True, depth_enabled=True)`, again only when no frame came for 3 s
  (a switch is the restart tier, like_keras A80); a sentinel process (`unview`, its own session) switches the streams off when
  the host kills the watch;
- else **a viewer window** (driver_obsbot abe94de, `VIEW_WINDOW_S = 3`): `identify` every `RENEW_S = 1` s keeps the part's
  stream open; it closes 3 s after the last ask.
Each NEW frame is drawn on its own thread per stream (newest only; JPEG previews at most 1280 wide); the host wakes MJPEG
streams on each frame record (`Host.wait_frame`) and never serves a frame older than 1.5 s as live; the page draws each part on a
canvas from a fetch stream (`contract-page.js` stream reader) and logs capture stamp beside paint time in `window.IOLatencyLog`.
like_keras A81 keeps the newest value per port for a reader that falls behind instead of dropping it.

The same lane wrote a viewer window for driver_realsense too (branch `archive/viewer-window-realsense` there, not landed): the
stream switch landed on its main at the same time, and two ways to stream one camera would be one too many.

## Consequences
- Pictures at the camera's rate while a page looks; a viewer-window camera idles 3 s after the last ask; nothing but the
  stream switch is written to it.
- Open: on the live D405 (robot_components 3f1c198, driver_realsense 8ed26ce) a set_config switching the streams OFF was
  answered "restarted" and the camera kept streaming, so after a look the D405 can stay streaming until its deployment
  restarts. That is the switch's bug, reported to its owner; the sentinel's off is the contract's way.
- The first picture still waits for the camera's cold start (holder check + pipeline start): the 500 ms line fails until a
  deployment may stream before the click (the option above, Zach's call).
- Evidence: reports/stream-latency-2026-12-11.html, bench/streams/, tests/test_acceptance_foxglove_latency.py.
