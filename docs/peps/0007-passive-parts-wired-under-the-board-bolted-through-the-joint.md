---
type: decision
id: "0007"
title: "Passive parts: a wired motor is a row under its board, a bolted gearbox or link is reached through the joint; the hardware folder is a source beside discovery"
package: io-diagnostics
status: accepted
date: 2026-12-10
decided_by: Zach (Pendulum Milestone 1 brief)
supersedes:
superseded_by:
related: ["[[0006-a-computer-s-sub-parts-are-parts-with-their-own-pages]]", "[[Decisions/robot_msgs/0003-hardware-component-contract-v1|robot_msgs 0003]]"]
tags: [decision]
---

# 0007 · Passive parts: a wired motor is a row under its board, a bolted gearbox or link is reached through the joint; the hardware folder is a source beside discovery

## Context
Pendulum Milestone 1 (2026-12-10): a moteus board gets its contract page (robot_models `SERVO.page`: State, Command, Settings) the
way the Computer's parts got theirs ([[0006-a-computer-s-sub-parts-are-parts-with-their-own-pages|0006]]). A joint is more than its
board: the CAN 11 pendulum is a moteus r4.11 driving a JMC 60ASM200 motor through a StepperOnline AD60-G10 gearbox, with a link
plate on the output. None of those three has a driver, so discovery never reports them. Where do they show in RobotDx?

The deployment already writes them down: its hardware folder (robot_msgs hwc/1), e.g.
`bam_ws/src/core/bam_robot_descriptions/hardware/pendulum_can11/hardware.py`, lists per joint (`ComponentSpec`, by CAN id) the
parts it is built from as `PartUse(<robotparts id>, <role>)`.

## Decision
- **RobotDx's tree is the connection tree**: what is wired to what, as discovered. It is not the assembly tree.
- **A motor is wired**: its phase leads (and encoder) go to its board. So it may be a row below the board: `<board>/motor`,
  `via` the board, `kind: part`, `identity.model_id` = its robotparts id (`jmc-60asm200-5-1024c`). No reading, no page, no
  status of its own: it has no driver to read it.
  - WHY `via` and not `part_of` (the first sketch said `part_of`): `contract/record.py` keeps identity off a `part_of` part
    ("a part carries no identity; it belongs to the physical parent"). A motor is its own product with its own identity, wired
    to the board, not a piece of it, so it is reached `via` the board as a board is reached via its bus. The tree draws both the
    same way.
- **A gearbox and a link plate are bolted, not wired**: they belong to the kinematic / assembly tree. They are never nested
  under the board. They are reached from the board's page through `SERVO.page`'s `Link` to the joint ("→ joint can11_hinge"),
  where the deployment's `PartUse` list for that joint is shown.
- **The hardware folder is a new source for RobotDx, beside discovery.** A part with no driver gets its entity from the folder.
  First slice (adds-only): the moteus plugin takes `--hardware-folder <dir>` before its verb; for a folder whose `bus` is this
  adapter (`fdcanusb:<serial>`) it emits the motor row for each board the folder names, and names the board's servo reading
  after the joint (`ServoState.name = ["can11_hinge"]`). A folder that does not load (missing, stale lock) is one `warn`
  status on the adapter (`<adapter>: hardware folder`, `HardwareFolderUnreadable`), never a crash; a folder for another
  adapter adds nothing.

## Consequences
- driver_moteus abb7a42 (`src/driver_moteus/diagnostics.py`): `describe` declares `contract: servo` + the SERVO page;
  `diagnose` adds one `reading` per board that answered (ServoState in SI from the default query reply it already reads: no new
  frame, no write) and, with `--hardware-folder`, the motor rows. Tests: driver_moteus `tests/test_diagnostics_contract_page.py`.
- Fixture: `tests/fixtures/plugins-moteus-contract-page` replays that plugin's output on F1's fdcanusb 272813EF (CAN 11 with the
  pendulum_can11 folder). Run it: `serve --fixture F1 --plugins tests/fixtures/plugins-moteus-contract-page --port 0 --no-udev`.
  Evidence: `reports/media/moteus-contract-page-2026-12-10/*.png` (gitignored media).
- Live config: `plugins.d/moteus_servo.toml` turns it on with one more option before the verb,
  `"--hardware-folder", "/home/bam/bam_ws/src/core/bam_robot_descriptions/hardware/pendulum_can11",` (not changed here).
- Open, not done: the joint page the `Link` goes to (where the `PartUse` list and the bolted parts show) does not exist in
  RobotDx yet; the `Link` renders as a label. A motor row inherits its board's USB link chip and reads "never heard": a passive
  part's header should say "from the hardware folder" instead. Both are RobotDx changes for a later slice.
- Undo: revert the driver_moteus commits (the plugin's output goes back to entities and statuses only) and this file.
