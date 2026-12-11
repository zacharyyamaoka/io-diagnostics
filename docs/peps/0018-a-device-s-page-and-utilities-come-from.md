---
type: decision
id: "0018"
title: "A device's page and utilities come from its registry contract before any owner runs, and pressing one with no owner starts it"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0012-robotdx-reaches-a-part-only-through-its-like]]", "[[0015-robotdx-reads-the-driver-registry-from-robot-driver]]", "[[0016-the-owner-deployment-is-the-device-s-layout]]", "[[0017-every-part-s-page-shows-the-same-five]]", "[[Decisions/robot_drivers/0006-the-component-launcher|robot_drivers 0006]]", "[[Decisions/robot_drivers/0007-robotdx-may-call-launch|robot_drivers 0007]]"]
tags: [decision]
---

# 0018 · A device's page and utilities come from its registry contract before any owner runs, and pressing one with no owner starts it

## Context

Until now a plugged fdcanusb with no like_keras owner showed an empty row: "claimed, no owner" and nothing else, because a page and
its utilities came only from the owner's own description (PEP 0016) and RobotDx only attached (PEP 0006: RobotDx "never calls
launch"). The RobotDx device-pages build contract v1 (2026-12-11) proposed: show the device's page from its robot_drivers contract
before any owner runs; its Utilities = the contract's standard ones + the running driver's live list (cached per driver + version;
greyed with "Start owner" when the owner is down) + the registry's owner-free utilities + the host's own; pressing a utility with no
owner = launcher.ensure, then the run. Zach, 2026-12-11: "Ok I completley agree, please dispatch sub agents to build this all out".

## Options

- **Keep attach-only (PEP 0006 as written).** The page stays empty until someone starts the owner by hand. Lost: a plugged device
  is the moment a person looks, and the contract already knows its page and utilities.
- **Ask the driver for its page and utilities in a probe subprocess.** Lost to PEP 0015: RobotDx runs no driver process to read the
  registry. The catalog is a data file (`robot_drivers/contracts.json`) in the driver's own `.venv` (checkout fallback).
- **Start the owner as soon as a device is claimed.** Lost: a viewer that launches owners races udev's own (PEP 0006), and a
  dry run must never change anything. Only a person's confirmed run starts an owner.
- **Chosen:** the registry claim names the row's contract; the page and the standard utilities come from the catalog; the owner's
  live list (DESCRIBE `params.utilities`) wins while it runs and is cached as "last seen"; a confirmed press with no owner calls
  `robot-drivers launch` first.

## Decision

`io_diagnostics/host.py`: `_device_claim` (the Developer view's claim over `host.device_registry`, live hosts only),
`_registry_page` (`device_page.registry_page` when nothing reported a page), `_merged_utilities` (`device_utilities.merge`: plugin >
owner-free > owner (live > cached > standard) > host, each item with `source`, `owner_state`, `starts_owner`) and
`_plan_device_utility`: an owner's utility runs over the owning plugin's `act` (`plugins/component_subscriber.py`: `lk call <addr>
<part>__request`, args `[1.0]` = dry run); with the owner down its dry run is a static plan (`will_start_owner`) and its confirmed run
calls `launcher.ensure` (NoLauncher / LaunchRefused refuse); an owner-free one runs `<driver>/.venv/bin/python -I -m <module>` as a
RUN under the host's utility hold; `start_owner` is a host utility. Every real run of these needs RobotDx's own token from its dry
run (`_redeem_confirm`): the owner and `driver_moteus.ownerless` compute no token the person read, so RobotDx's confirm is the gate.
The owner's live lists are cached in `<state>/utilities/<driver>/<version>.json` (`utility_cache`). The page: a source chip per
utility, owner-down rows greyed with one "Start owner" button (`web/detail/d6.js`), and the registry page's one-line note
(`web/detail/contract-page.js`). This supersedes PEP 0006's "RobotDx never calls launch" for a person's press (robot_drivers PEP 0007).

## Consequences

- A plugged device has its page and Utilities at once; values appear when its owner runs.
- The owner's `reset` hides the host's `reset` on a contract row (the host's ladder stays on `reset_port`). Undo: move `"host"` ahead
  of the owner family in `device_utilities.PRECEDENCE`.
- The last-seen cache is keyed by the driver repo's version + sha, not the version the running owner was built from; the chip says
  "last seen".
- An owner-free utility scoped to a child contract (moteus' are `servo`) shows on the board rows, which exist only while the owner
  runs, and an `exclusive` one is blocked while it runs: such utilities are reachable from a row only through the CLI until a device
  row offers them with a board picker.
- Tests: `tests/test_device_utilities_wire.py`, `tests/test_device_utilities_wire_fixes.py`, `tests/test_utilities_owner_down.js`.
