---
type: decision
id: "0020"
title: "An owner-free utility runs in robot_drivers' runner stack, not the driver's own env"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: the PEP 0018 dispatcher (fix lane, after the independent verifier)
supersedes:
superseded_by:
related: ["[[0018-a-device-s-page-and-utilities-come-from]]", "[[0015-robotdx-reads-the-driver-registry-from-robot-driver]]", "[[Decisions/robot_drivers/0006-the-component-launcher|robot_drivers 0006]]"]
tags: [decision]
---

# 0020 · An owner-free utility runs in robot_drivers' runner stack, not the driver's own env

## Context

PEP 0018 ran an owner-free utility (`[[driver.utility]]` with `needs_owner = false` and a `module`) as
`<driver>/.venv/bin/python -I -m <module>`. The independent verifier found two problems with that:
a driver deployed by `robot-drivers deploy` (`~/.local/share/robot-drivers/drivers/<name>`) does not have to carry an env of its
own, and RobotDx then refuses NotInstalled. robot_drivers also runs every owner as ONE runner stack (PEP 0006 amendment): robot_drivers' own
interpreter plus `launcher.compose(<repo>)`. Running in the driver's own env mixes that driver's older robot_msgs with a newer
robot_drivers. On 2026-12-11 that mix killed the D405 and PIXY owners on an ImportError.

## Options

- **The driver's own `.venv/bin/python` (PEP 0018 as built).** This loses on the deployed case, where there may be no env, and
  on the version mix described above.
- **Import robot_drivers in RobotDx and call compose in-process.** This loses because RobotDx imports no driver and no
  robot_drivers (PEP 0015), and because a vendor SDK must never load into the viewer.
- **Chosen: a subprocess in the runner stack.** The command is
  `<runner python> -I -c <shim> <repo> <module> --device … --utility … [--node] [--new-id] [--dry-run]`. The runner is
  `$IO_DIAGNOSTICS_RUNNER_PYTHON`, by default `~/robot_drivers/.venv/bin/python3`. The shim refuses with one UtilityResult line
  (exit 2) when `runner_version_problem` finds a Python minor mismatch. Otherwise it calls `compose(repo)`, exports the driver's
  paths on `PYTHONPATH` for the utility's child steps, and runs `<module>` as `__main__`.

## Decision

`io_diagnostics/ownerless_run.py` defines `RUNNER_ENV`, `SHIM`, `runner_python()` and `argv()`. `host._plan_device_utility` uses it
for every owner-free run: the dry run runs on pipes, and the real run is a RUN under the host's utility hold. NotInstalled now
means only that the runner interpreter is missing. The page's `argv` is exactly the command that runs. This supersedes the
"`<driver>/.venv/bin/python -I -m <module>`" clause of PEP 0018. The rest of PEP 0018 stands.

## Consequences

- An owner-free utility of a deployed driver runs whether or not that copy has an env. The run used
  `~/.local/share/robot-drivers/drivers/driver_moteus`, and only the dry run of `check_firmware` was done, under
  `no_device_run.py`. Its result was `ok: true`. `driver_moteus.ownerless` was imported from the deployed `src`, `robot_drivers`
  from `~/robot_drivers`, and `robot_msgs` from the runner.
- Child steps: driver_moteus starts some steps as `sys.executable -m moteus.moteus_tool` or `-m driver_moteus.diagnostics`, which
  inherit `PYTHONPATH`. In those children the driver's site-packages come before the runner's, so they run against the driver's
  own pins, as they did before.
- A driver whose env is a different Python minor from the runner is refused with that reason, just as its owner would be.
- Tests: `tests/test_device_utilities_runner.py`. It covers the argv with a fake runner, NotInstalled, and the real
  `~/robot_drivers` runner composing a tmp driver whose child step finds the driver.
