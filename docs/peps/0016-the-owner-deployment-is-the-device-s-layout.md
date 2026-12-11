---
type: decision
id: "0016"
title: "The owner deployment is the device's layout"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0012-robotdx-reaches-a-part-only-through-its-like]]", "[[0013-a-developer-view-of-the-driver-registry-and]]", "[[0015-robotdx-reads-the-driver-registry-from-robot-driver]]", "[[Decisions/driver_moteus/0005-the-fdcanusb-owner-deployment-lives-in-driver-moteus|driver_moteus 0005]]"]
tags: [decision]
---

# 0016 · The owner deployment is the device's layout

## Context
Zach, 2026-12-11 (Daily Note, "when I plug in a canfd"): "it sees the USb plug in. then it can almost say like found it in the
registery and assigned this driver to it ... then I would expect it to come up in the tree ... the bus is like a parent and then each
thing on that buss appears as a child, so in this case each like can 11, etc. would appear as a child underneath. and when I click
on it then it gets its own page." On where that lives: "the usb tells us the driver. and then I guess the driver can tell us the layout
for like it and any children it that device may have". Then: "yes it all needs to be via like keras etc, no more of this direct
stuff ... please make 5 proposals ... does the driver like directly emit it? or do we have just like a parralel registery?"

Until this, `plugins.d/moteus_servo.toml` (PEP 0012) matched the host and listed one firmware-twin board by hand, so a plugged
fdcanusb showed as a bare USB device and a "CAN bus (firmware twin)" hung on the computer.

## Options
Criteria: gate, everything reaches RobotDx through like_keras (his words); 40 % the real electrical devices that answer, an
undeclared board too; 25 % one opener per device; 20 % no RobotDx code per driver; 15 % smallest new piece.
1. **A driver `layout(serial)` function RobotDx calls.** Lost: the plugin would open the port and scan, the "direct stuff".
2. **A parallel registry file of children.** Lost: a second source of truth that cannot show a board nobody listed.
3. **A static layout template beside MATCHES, ids from a bus port.** Lost: two descriptions of one thing, bound to drift.
4. **The owner deployment IS the layout** (chosen).
5. **SocketCAN sniffing (`can0`).** Lost: not like_keras, sees only chattering boards; kept as a possible owner transport.

## Decision
The driver supplies one builder, its like_keras owner for a device (`driver_moteus_owner`): a flat system whose component `self` is
the adapter itself (CanBusComponent: the CAN-FD status is the adapter's page) and one ServoComponent `can<id>` per board its own
read-only scan found. No bus row (Zach, 2026-12-11, later the same day: "I am not sure if I agree with the Bus having its own entity
as the bus doesn't really exist as a device. the only devices are the canfdadpater and the FOC things"). The declaration names it
(`[component] owner`, `matches` the adapter's USB ids). `plugins/component_subscriber.py` (`read_owner`, `owner_rows`) only ATTACHES
to the device's owner socket (`$XDG_RUNTIME_DIR/like_keras/<device key>.sock`, PEP 0013's rule; "agreed that robot DX baseically
should just attach"); with none answering, the adapter reads "claimed by moteus_servo; no owner" (unknown, not an error). It reads the
deployment's own description (`PortClient.sheet`): every component is a row (dotted path -> tree path, `self` is the device row),
connected `via` its parent, its page from its contract (component class -> robot_drivers.COMPONENT_CLASS), its label the part's own
name from its reading. The host logs `DriverMatched` the first time a driver's job is made for a device (`io_diagnostics/host.py`
`_driver_matched`).

## Consequences
- RobotDx holds no moteus code: another driver's owner gets rows and pages for free. Gearboxes and other robot parts do not appear
  (not in an owner's system): real electrical devices first, the robot description layers on later.
- Starting owners is udev + `lk-owner@<key>.service` (the plug-in chat's lane). Until it lands an owner is started by hand
  (the driver's one-line command); RobotDx never starts one, so it never races an owner for the port.
- The Command tab (PEP 0011's console) is not offered on the real declaration: its real backend has not run on hardware.
- PEP 0012's twin declaration is now `tests/fixtures/plugins-component/moteus_twin.toml`. Its three twin tests fail since driver_moteus
  1135d14 (11:42) imports `robot_drivers.foc`, which only robot_drivers' unmerged `lane/foc-driver` has.
- Evidence: `tests/test_component_plugin.py` (the plug-in story on a fake machine through `tests/fixtures/plugins-component/fake_owner.py`).
