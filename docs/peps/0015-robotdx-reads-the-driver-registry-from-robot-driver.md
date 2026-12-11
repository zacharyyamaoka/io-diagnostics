---
type: decision
id: "0015"
title: "RobotDx reads the driver registry from robot-driver.toml files, not entry points probed in each driver's env"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes: "[[0013-a-developer-view-of-the-driver-registry-and]]"
superseded_by:
related: ["[[0013-a-developer-view-of-the-driver-registry-and]]", "[[Decisions/robot_drivers/0005-a-driver-registers-its-devices-as-static-driver|robot_drivers 0005]]"]
tags: [decision]
---

# 0015 · RobotDx reads the driver registry from robot-driver.toml files, not entry points probed in each driver's env

Supersedes only the **source** half of [[0013-a-developer-view-of-the-driver-registry-and]] (where the registry comes
from). The Developer view itself, its three tables, claim strength, permissions and holders stay as 0013 decided.

## Context

0013 read the registry by listing the `robotparts.drivers` entry points in each `~/driver_*` repo and running that repo's
`.venv/bin/python` on `io_facts/registry_probe.py` to read `discovery.MATCHES`. The same afternoon it was clear there were two
registries for one thing: robot_drivers' `robot-driver.toml` files (every driver, the D-ladder) and these entry points.
driver_chnspec, driver_hikrobot and driver_iot_relay have a `robot-driver.toml` but no entry point, so RobotDx could not see
them; a driver whose `.venv` was not built could not be matched.

Zach, 2026-12-11: "any USB/ethernet device you plug into a computer. we can parse the port, permissions, etc get all that
info. and then we look up in the registery. and then there is basically like a standard way that it needs to look ... please
make this kinda a stable release with a gate."

## Options

1. **Read every repo's `robot-driver.toml` (schema 2) with `tomllib` (chosen).** One registry, owned by robot_drivers
   (its PEP 0005); static data, so the stdlib-only host imports no driver and runs no process.
2. **Keep the entry-point probe, add the missing entry points.** Lost: still two registries, still a built env per driver,
   still a subprocess per driver on the host.
3. **Import robot_drivers in the host and call its matcher.** Lost: the host is stdlib-only (it runs beside a powered
   arm); robot_drivers pulls robot_models, numpy and like_keras.

## Decision

`io_facts/registry.py` finds main checkouts one level under `~` (or `IO_DIAGNOSTICS_DRIVER_ROOTS`) holding a
`robot-driver.toml` (a worktree, whose `.git` is a file, is skipped), and makes one row per `[[driver]]` with its
`[[driver.match]]` entries (`{key, manufacturer, product}`; `{hostname}` expanded). `registry_probe.py` is deleted. The
public matcher API (`parse_key`, `key_matches`, `pattern_fields`, `Registry`) is unchanged. `io_diagnostics/developer.py`
claims a USB device only when the match's manufacturer and product substrings are in the device's strings; a driver with no
match is "registered, claims no device", calm. The `robotparts.drivers` entry point stays for robotparts' imports; it is no
longer the registry.

The release gate (`tools/release_gate.py`, the first `stable.build` step of `stable-preview.json`) runs the Developer-view
tests, `robot-drivers check` over every registered driver, and a parity check that robot_drivers' matcher and this host's
give every recorded plugged device the same driver and strength. A red gate aborts the Stable promote.

## Consequences

- Every registered driver shows on the Developer view, including chnspec, hikrobot and iot_relay.
- A wrong declaration is stopped twice: by `robot-drivers check` when the driver lands, and by the release gate before a
  Stable promote.
- Accepted: two matchers (robot_msgs-based in robot_drivers, stdlib here). The parity step is what keeps them one.
- Evidence: `tests/test_developer_view.py` (written first), `tools/release_gate.py`.
