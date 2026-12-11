---
type: decision
id: "0014"
title: "The app is renamed io-monitor, not port monitor"
package: io-monitor
status: accepted
date: 2026-12-11
decided_by: Claude (Opus 5.5), on Zach's ask
supersedes:
superseded_by:
related: ["[[0013-a-developer-view-of-the-driver-registry-and]]"]
tags: [decision]
---

# 0014 · The app is renamed io-monitor, not port monitor

## Context
Zach, 2026-12-11 (daily note): "lets please rename it then io-monitor Or do you think we should call it port monitor? I just want to move away form daignistoics as that means somethign very particular and I feel this does more than just that this is closer to the driver level almost..."

The app watches every port on a computer (USB, PCI, Ethernet, serial, video, CAN behind an adapter), shows each one's logs, and offers gated resets. "Diagnostics" in robotics means health checks on readings, and that job belongs to `robot_diagnostics`, which stays as named.

## Options
- **io-monitor (chosen).** It matches the existing `io_facts/` layer and covers more than plugs and sockets (buses, interfaces, video nodes).
- **port-monitor.** Lost because "port" already means something in like_keras (a component's input or output port), and this app will read like_keras sockets. With both in one sentence ("the port monitor shows the servo component's ports"), the word stops meaning one thing.
- **device-manager** (after Windows Device Manager, the closest stock reference app). A fair name, but Zach asked between the two above; worth revisiting if the app grows driver install/enable/disable.
- **Keep io-diagnostics.** Lost: Zach's ask.

## Decision
The product, the GitHub repo (`zacharyyamaoka/io-monitor`, which GitHub redirects from the old URL) and the workspace folder (`~/bam_ws/src/core/io-monitor`, entry `core/io-monitor` in `bam_ws.repos`) are now io-monitor. `~/bam_ws/src/core/io-diagnostics`, `~/io-diagnostics` and `~/io-monitor` are symlinks, so running servers, peer worktrees and old paths keep working.

Stage 2 (not done here): the Python module `io_diagnostics` → `io_monitor`, the distribution name, the CLI, the `IO_DIAGNOSTICS_*` env vars, the stable-preview app id `robotdiagnostics`, and the imports in driver_moteus, robot_diagnostics and robotdx_agent. That rename is a contract change across four repos, so it lands alone, once the peer sessions working in this repo on 2026-12-11 have landed.

## Consequences
- Undo stage 1: `gh repo rename io-diagnostics -R zacharyyamaoka/io-monitor`, swap the folder and symlink back, and revert the bam_ws commit.
- Until stage 2 lands, code and docs still say io_diagnostics and RobotDx in places; the README headline and app name say io-monitor.
