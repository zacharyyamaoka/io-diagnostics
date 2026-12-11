---
type: decision
id: "0013"
title: "A Developer view of the driver registry and device claims reads each driver's own env and lives on the dx page"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: Claude (Opus 5.5), on Zach's ask
supersedes:
superseded_by: "[[0015-robotdx-reads-the-driver-registry-from-robot-driver]]"  # the registry source only
related: ["[[0001-robotdx-on-data-ui]]", "[[0012-robotdx-reaches-a-part-only-through-its-like]]"]
tags: [decision]
---

# 0013 · A Developer view of the driver registry and device claims reads each driver's own env and lives on the dx page

## Context

Zach, 2026-12-11: "In robot DX it would be nice if there was like a developer like view. or something where I can see the device
registery, etc. maybe like the permissions etc all the port stuff. I mean you can make thoose views serpately but having an entry
point in robot dx feels natural."

Drivers register under the entry-point group `robotparts.drivers` and declare the devices they claim as `MATCHES` (robot_msgs
`DeviceAddress` patterns): the Linux modalias pattern, which Zach confirmed the same day ("great ok we can follow the same pattern").
The host is stdlib-only and must never import a driver. No Python environment on this machine has every driver installed. The planned
next step (not built) is one owner process per device with a like_keras attach socket named by the device key; a parallel research
lane is checking prior art for it. The prior-art lane also found that driver_moteus' ids are generic (0483:5740 is ST's Virtual COM
Port, 1209:2323 candleLight), so a vid:pid-only claim can land on the wrong device.

## Options

Where the registry is read:

1. **Each driver repo's own `.venv/bin/python -I io_facts/registry_probe.py` (chosen).** It lists the entry points installed in that
   env and reads `MATCHES` there; the host only reads JSON. Main checkouts of `~/driver_*` (a worktree's `.git` file skips copies),
   overridable by `IO_DIAGNOSTICS_DRIVER_ROOTS`.
2. One shared env with every driver: none exists, and building one would make this page own a dependency set nobody runs.
3. `uv run --project <driver>`: may sync (writes the disk under a powered arm, PEP-level rule in memory); a missing `.venv` is shown as
   "not installed" instead.
4. Parse `MATCHES` statically from source: robot_msgs constructors and generated tuples (`*(Usb(v, p) for ...)`) are code, not data.

Where the view lives:

1. **A destination of the dx page (`/dx/?go=developer`), three data-ui tables from `dx/dashboards/developer.base` (chosen)**, with
   a Developer button in the classic page's L1 ribbon and its Ctrl-K palette that opens it. data-ui's table gives sorting, search,
   row open (detail on demand), resizable columns and the side panel for free, and the house rule is tables start from data-ui.
2. A hand-drawn page in the classic shell (like the Deploy / Teleop / Data placeholders): would mean a hand-rolled table.
3. Three separate pages (Zach allowed it): one entry point was what he said "feels natural".

How a socket is tied to a device: its file name IS the device key (`usb:0483:5740:272813EF@1-3.sock`), nothing parsed out of it, so
whatever naming the owner-process design settles on only has to produce that key.

## Decision

`io_facts/registry.py` (stdlib: projects, keys, a matcher mirroring robot_msgs `matches`, a cached background `Registry`),
`io_facts/registry_probe.py` (runs in the driver's env), `io_facts/dev_access.py` (owner, group, mode, both group sets, the kernel's
`os.access` for ACLs) and `io_diagnostics/developer.py` (the three tables) behind `GET /api/v1/developer/{drivers,devices,ports}`.
Each row is one calm answer; `▲ warn` only for: a vid:pid-only (or vendor-only) claim, two drivers claiming one device, a claimed
device with a /dev node nobody holds and no attach socket, a node opened by two processes, a node you may not open, an attach socket
nobody answers on. A claim on a device's netdev (driver_computer's `NetworkInterface()` on an fdcanusb's `can0`) is listed as the
node's, not the device's. A driver may declare `MATCH_STRINGS = {pattern key: (substring, ...)}` to make a claim strong; no driver
does yet (driver_moteus is a separate change).

## Consequences

- Reading needs no driver dependency in the host; a driver with no `.venv`, no `MATCHES` or a failing import is a row that says so.
- The first read costs about a second per driver (cached until a project's `pyproject.toml`, `uv.lock` or `.venv` changes).
- Today every USB claim on this machine is weak (amber): that is the true state until drivers check product strings.
- Proof: `tests/test_developer_view.py` (fake machine, real driver_moteus probe, robot_msgs as the matcher's oracle),
  `tests/test_developer_page.js` (the real page, light and dark), `reports/developer-view-2026-12-11.html`.
