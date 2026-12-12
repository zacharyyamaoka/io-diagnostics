---
type: decision
id: "0019"
title: "RobotDx starts and stops a device's owner through component-launcher, and Detach drops only its own reads"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0012-robotdx-reaches-a-part-only-through-its-like]]", "[[0018-a-device-s-page-and-utilities-come-from]]"]
tags: [decision]
---

# 0019 · RobotDx starts and stops a device's owner through component-launcher, and Detach drops only its own reads

## Context

Zach, 2026-12-11: "I almost just imagine like you have a button in robotdx to start/stop component... so if its not running then you
get start/stop if it is running you get attach/detach. if another thing wants to run, then it can kinda like boot robotdx and start it
itself and then robot dx can attach to that new process. like robot dx is a debugging thing it shouldn't take precedence really".
A device's owner (a like_keras deployment holding it) is started and stopped by a new `component-launcher` CLI with a frozen contract:
human lines, then one JSON object `{device, name, state, address, pid, unit, started_by, why}` as the last stdout line; exit 0 / 3
already-running / 11 refused / 2 usage.

## Options

- **Call `component-launcher` as a subprocess (chosen).** RobotDx imports no driver and no launcher code (PEP 0015's rule); the
  CLI's JSON passes straight through to the page, so the contract has one owner.
- Import the launcher in-process: faster, but couples RobotDx's env to every driver's and breaks the no-driver-import rule.
- Grow PEP 0018's `start_owner` utility (Utilities tab, `robot-drivers launch`) into stop/attach/detach: buttons there sit behind a
  dry run + confirm meant for device-changing actions, and Attach/Detach change nothing on the device. Kept as is; the peer lane
  repoints its `launcher.ensure` at `component-launcher start` itself.
- Detach stops the owner: lost. RobotDx "shouldn't take precedence"; something else may be using the owner.

## Decision

`io_diagnostics/owner_control.py` (`status`, `start`, `stop`) runs the binary from `IO_DIAGNOSTICS_COMPONENT_LAUNCHER_BIN`
(default `~/component_launcher/.venv/bin/component-launcher`). `io_diagnostics/server.py` serves `GET /api/v1/owners[?device=|?path=]`
and page-only `POST /api/v1/owners/{start,stop,attach,detach}`; every answer is the CLI's object plus `exit`, a refusal a 200 with its
`why`. Attach/Detach is RobotDx's own read connection only: `Host.detached` (memory, device ids) pauses that device's
`via = "like_keras"` jobs through the existing pause path (`Host._detached_pause` in `_mark_paused`), so the row says
"paused: detached in RobotDx". The header buttons (`web/detail/owner-buttons.js`, mounted by d6's header): not running → Start;
Stop only after this page pressed Start and the owner is up; running → Detach / Attach; held-by-other → Start disabled with the why;
a refused press shows its why inline.

## Consequences

- No ownership transfer and no auto-start in v1: RobotDx never stops an owner it did not start from this page.
- Detach is forgotten on a RobotDx restart (attached again): acceptable for a debugging view; persist it if it bites.
- Polls `status <device> --json` every 3 s while a device page shows: one subprocess per poll.
- Evidence: `tests/test_owner_control.py` (fake launcher: argv, exit codes, refusals, page-only writes, detach/attach),
  `tests/test_owner_buttons.js` (the button state machine and a refused start).

## Amendment 2026-12-11: the `lk` CLI, and "deployment" in place of "owner"

There is no `component-launcher` package. Zach, 2026-12-11: "this is something that like Keras is going to deal with completely. We
don't really have to think about it. To launch it, all we'll have to do is do like the like Keras CLI command to just like start,
stop, run, or whatever. And then we can just like attach to it". So:

- The binary is `lk` from robot_drivers' env (`IO_DIAGNOSTICS_LK_BIN`, falling back to `IO_DIAGNOSTICS_COMPONENT_LAUNCHER_BIN`,
  default `~/robot_drivers/.venv/bin/lk`): that env registers robot_drivers' device resolver (the `like_keras.targets` entry
  point). Verbs `lk status [<key>] --json`, `lk start <key>`, `lk stop <key>`; the JSON contract and exit codes are unchanged.
- Nothing a person reads says "owner": a device has a running like_keras deployment that RobotDx starts, stops and attaches to.
  The routes are `/api/v1/deployments` (+ `/start`, `/stop`, `/attach`, `/detach`; no alias for `/api/v1/owners`, which lived
  only a few hours), the list key is `deployments`, and the buttons' tooltips and the paused row say "deployment". Python file
  names and internal identifiers keep "owner".
