---
type: decision
id: "0012"
title: "RobotDx reaches a part only through its like_keras component"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0005-robotdx-draws-every-part-s-page-from-its]]", "[[0011-the-command-tab-s-50-hz-resend-lives]]"]
tags: [decision]
---

# 0012 · RobotDx reaches a part only through its like_keras component

## Context
Zach, 2026-12-11: "from now on robotdx should only communicate to component via like keras component".

Until then RobotDx ran each driver's own `diagnostics` module as a subprocess (`python -m driver_moteus.diagnostics diagnose`),
which opened the fdcanusb and spoke to the boards itself: a private second path to the part beside the like_keras component
(`robot_drivers.component(part)` -> `robot_components.ServoComponent`) that every other consumer uses. The component already
publishes `current_state`, `current_config` and `diagnostics` on the standard robot ports, and its contract carries the SERVO page,
so RobotDx had everything it draws on one seam it did not use. robot_drivers' D4 rung ("plug it in and every tab fills ... device
comms via like_keras") was a skip because nothing in RobotDx subscribed to a component.

## Options
- **Keep the per-driver subprocess, add a component reading beside it.** Lost: two paths to one part, and the subprocess is the
  one that opens the device; the ask is "only".
- **Import like_keras / robot_drivers into the host.** Lost: the host stays stdlib-only (bam_ws core rule) and never imports a driver.
- **One host-owned subscriber, run like a plugin in an env that has like_keras** (chosen). It reads each part's component through
  the like_keras attach socket (`like_keras.ports.PortClient`, what `lk echo` uses), so a part RobotDx starts itself on a twin and
  a part already running in the rig's always-on deployment (`attach = "unix:..."`) are read by the same code.

## Decision
`plugins.d/*.toml` gains `kind = "component"` with `[component]` (`contract`, `[[component.parts]]` each naming `driver =
"module:Callable"` + `args`, or `attach`). `io_diagnostics/plugins.py` turns it into an ordinary driver spec whose command is
`plugins/component_subscriber.py` with `via = "like_keras"`; the runner is unchanged. The subscriber builds the part, wraps it with
`robot_drivers.component`, runs it in a one-component like_keras deployment exposing the three ports, subscribes, and writes the
entity, the component's diagnostics as its status (a silent port is an error naming it) and one `reading` on the contract's page.
A driver that has a component is listed in `plugins.COMPONENT_DRIVERS` (`driver_moteus`), and a `kind = "driver"` declaration
that runs it is refused with the fix named. A part whose type robot_components has no component for is an error row
(`NoComponent`), never a fallback to the device. `plugins.d/moteus_servo.toml` is the first: CAN 11 on driver_moteus' firmware twin.

## Consequences
- RobotDx's moteus rows no longer scan the real bus: the bus scan, inventory, firmware check, conveyor and hardware-folder rows of
  `driver_moteus.diagnostics` are gone from the live view until the rig's servos run in an always-on deployment to attach to (or a
  part is declared `backend = "real"`, read-only). Accepted: hardware is off, and the ask is the seam, not the coverage.
- No `act` on a component part yet: an action is a write on the component's ports (`set_state`, `set_config`, `request`).
- The Command tab's console (PEP 0011) is still its own process on the twin; moving it onto the component's ports is next.
- robot_drivers' `test_d4_robotdx` now runs this subscriber (D4 off the device). Servos pass. Cameras fail it for a real reason:
  like_keras' LKF wire carries arrays as f8/i8 only, so a uint8 Image comes back float64 and robot_msgs refuses it (held xfail,
  strict, in robot_drivers' own stock camera rulers).
- Evidence: `tests/test_component_plugin.py` (the shipped declaration through a real Host on the twin), the screenshot
  `reports/media/component-servo-page-2026-12-11.png`.
