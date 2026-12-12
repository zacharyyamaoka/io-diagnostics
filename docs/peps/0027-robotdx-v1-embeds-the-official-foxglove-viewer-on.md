---
type: decision
id: "0027"
title: "RobotDx v1 embeds the official Foxglove viewer on a parent-owned connection, proved headless on self-hosted Lichtblick until the org sign-in"
package: io-monitor
status: accepted
date: 2026-12-12
decided_by: agent (foxglove-embed-v1 lane), on Zach's ask
supersedes:
superseded_by:
related: ["[[0026-one-open-in-menu-per-entity-foxglove-local]]", "[[0025-a-component-s-row-opens-its-own-deployment]]", "[[0012-robotdx-reaches-a-part-only-through-its-like]]"]
tags: [decision]
---

# 0027 · RobotDx v1 embeds the official Foxglove viewer on a parent-owned connection, proved headless on self-hosted Lichtblick until the org sign-in

## Context
Zach, 2026-12-12: "I realised as I was doing this I wanted to achieve rerun and foxglove level performance. Honestly exactly what I
was doing here is essentially foxglove and rerun LOL!!! so instead of trying to match their performance I think we could just like
embed it almost? ... instead of having our own streaming thing... I think we should just build this on the foxglove websocket that
datarecorder will always be doing. so like v1 is foxglove embed (I want to use foxglove as it supports like bidirectional
communication) to replace what we have on each of those pages. (do this just in like a demo site to prove it out) and then v2 is
wiring our custom thing to the foxglove websockets?"

Zach, 2026-12-11 (commit 7368d0d): he bought Foxglove; stop using Lichtblick.

## Options
Weighted criteria (this situation): runs on localhost against each device's own recorder (25), bidirectional: client publish /
services / parameters (20), a layout injected per device from code (20), no sign-in for Zach (15), licence (10), maintenance (10).
Checked 2026-12-12 against current docs, npm and the repos:

- **Foxglove's official embed, `@foxglove/embed` 0.114.0 (MIT SDK; the viewer is Foxglove's SaaS at embed.foxglove.dev).**
  `selectLayout({storageKey, opaqueLayout, force})` takes our layout JSON; `setDataSource` switches device without a reload; a
  *parent-owned live transport* lets the embedding page own the WebSocket and tunnel frames to the iframe, which also keeps Chrome's
  Local Network Access rules (Chrome 142+, loopback sockets from a cross-origin iframe) out of the way. Publish, services and
  parameters all work over it. Costs: a Pro/Enterprise/Academic plan and the org's sign-in inside the iframe (docs.foxglove.dev
  /docs/embed, /docs/embed/parent-owned-live-transport, foxglove.dev/pricing "Embedded (iframe) viewer"); not offline; self-hosting
  the viewer (`src`) is Enterprise only. Measured here: it loads and stops at "Sign-in required" in headless Chrome. **Chosen.**
- **An iframe of app.foxglove.dev** (`/~/view?ds=foxglove-websocket&ds.url=...&layoutId=...`). Lost: it cannot be framed
  (`x-frame-options: DENY`, `frame-ancestors 'none'`, curl 2026-12-12) and takes a layout only as a cloud `layoutId`. It stays the
  "Open in Foxglove (web)" link of 0026.
- **Lichtblick (MPL-2.0, v1.31 static build, self-hosted from this origin).** Every criterion but one met: offline, no account,
  `?ds=foxglove-websocket&ds.url=...&layoutUrl=...` injects the layout, its WebSocket player does client publish, services and
  parameters (v1.23+ speaks `foxglove.sdk.v1`). Lost as the product because Zach bought Foxglove and retired Lichtblick (7368d0d),
  and because its only API is the URL: every device switch reloads the app (3-5 s to first picture, measured). **Kept as the
  demo's no-sign-in viewer**, so the whole path (device list -> recorder WebSocket -> per-type layout -> live panels -> Publish
  back into the device) is proved headless on the real hardware today.

## Decision
The demo (`prototypes/foxglove-embed/`) draws RobotDx's own device list (`/api/v1/state`, each USB row's `foxglove` answer from
`component_viewers.py`, i.e. the WebSocket the deployment advertises, like_keras A87; never a port of its own) and, for the
selected device, one viewer: `viewer=foxglove` (default) is `FoxgloveViewer` from the vendored `@foxglove/embed` with a
parent-owned transport (`app.js` `parentTransport`) and the device type's layout (`layouts.py`: camera, RGBD camera, CAN bus);
`viewer=lichtblick` is the self-hosted build with the same layout by URL. The camera layouts carry a Publish panel on
`outside.set_config`, which the recorder exposes only because record.toml names it (like_keras A91: `foxglove_client_publish =
["set_config"]`); a CAN bus deployment exposes no client-writable input.

## Consequences
- Zach signs in once to the Foxglove org in the browser that opens the demo and types the org slug (remembered); then the official
  embed is the viewer. Until then the Lichtblick switch shows the same thing.
- The parent page sees every frame (`window.FoxgloveTap`): v2's custom panels can read the same connection the embedded viewer uses.
- Pictures need the camera's own JPEG: a 1080p raw frame (6 MB) crashed the viewer's tab (EMEET PIXY on a recorder without A90).
- Measured against the latency ruler's thresholds (report `reports/foxglove-embed-v1-2026-12-12.html`): the embed does not meet
  them yet. Lichtblick paints a 1080p JPEG at 13-18 fps, and the inproc recorder drains every 100 ms (DataRecorder `hz=10`), which
  alone adds 0-100 ms before a frame leaves the deployment.
