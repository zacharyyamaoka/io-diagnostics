---
type: decision
id: "0008"
title: "A joint is a row via its board listing the parts its hardware folder names; a part the folder declares says so"
package: io-diagnostics
status: accepted
date: 2026-12-10
decided_by: Zach (Pendulum Milestone 1 brief); the shape by the implementing agent
supersedes:
superseded_by:
related: ["[[0007-passive-parts-wired-under-the-board-bolted-through-the-joint]]", "[[0006-a-computer-s-sub-parts-are-parts-with-their-own-pages]]"]
tags: [decision]
---

# 0008 · A joint is a row via its board listing the parts its hardware folder names; a part the folder declares says so

Amends [[0007-passive-parts-wired-under-the-board-bolted-through-the-joint|0007]]: it builds the joint step 0007 left open.

## Context
Pendulum Milestone 1 (2026-12-10): every part of the 1-DOF rack's CAN 11 pendulum must come up in RobotDx. After 0007 the board
had its SERVO page and its motor row, but (a) the page's Link "→ joint can11_hinge" was a dead label, (b) the gearbox
(stepperonline-ad60-g10-d14) and the arm plate showed nowhere, and (c) the motor row borrowed its board's "USB 2.0" chip and read
"never heard". The brief: show the joint's parts from the hardware folder's `PartUse` entries with their robotparts ids, never
nest a bolted part under the board, and do not fake a connection edge for "bolted to".

The record contract had two parent edges, `via` (connectivity) and `part_of` (composition, no identity). Neither says "this
joint is built from that gearbox": `part_of` forbids the gearbox's own identity (its robotparts id), and `via` would claim a wire.

## Options
- **A third parent edge** (`assembled_into`) on each part, the joint a parent: makes the gearbox a tree row, so it needs a place in
  the connection tree it does not have; lost (0007: the tree is the connection tree).
- **A `joint` contract page listing the parts**: a page never lists other entities (0006), and robot_models has no joint contract.
- **The list on the joint itself (chosen)**: `Entity.assembly`, one `AssemblyPart(role, model_id, path)` per part, `path` only for
  a part that has its own row. Not an edge; the host passes it through (paths rebased like `via`).

## Decision
- Record 0.2 addendum (`contract/record.py`): `AssemblyPart` and `Entity.assembly`; `Entity.declared_by` (the file that declares an
  entity no driver discovers); entity kind `joint`. Additive: an old line reads and writes as before.
- driver_moteus (`diagnostics.joint_entities`): with `--hardware-folder`, each board the folder names gets its joint row
  `<board>/<joint name>`, `via` the board (the board is how the joint is read and commanded) and a leaf: driver -> the board's
  row, motor -> `<board>/motor`, gearbox (bolted) -> no row. The motor and the joint carry `declared_by = <folder>`.
- Host: `node.links` resolves a contract page's Link (`joint:can11_hinge`) to the row of that kind and name, nearest this row
  (`host.page_links`); `_badge` gives no link badge to a declared entity. Page: the Link is a real link when resolved, else a
  label; the joint's Diagnostics shows "Built from" (role, robotparts id, open / "bolted · no row"); a declared entity's header
  reads "from the hardware folder <name> · not discovered: no link, no heartbeat of its own".
- The arm plate: pendulum_can11's folder (and its robot description's `parts`) does not name `bam-robotics-1-dof-arm-plate`; only
  robotparts' `user/builds/one-dof-pendulum.py` BOM does. Not invented here: a folder that adds `PartUse("bam-robotics-1-dof-arm-plate", "link")` shows it with no code change.

## Consequences
- Tests: `tests/test_joint_assembly.py` (record + host), `tests/test_pendulum_m1_pages.js` (the real page on
  `tests/fixtures/plugins-pendulum-m1`, a replay of driver_moteus' own output); driver_moteus `tests/test_diagnostics_joint_and_bus.py`.
- Evidence: `reports/media/pendulum-m1-robotdx-2026-12-10/` (gitignored media).
- Still open: the joint has no reading (no position of its own; the board's ServoState is its state); the gearbox and plate have
  no page of their own (robotparts has them); RobotDx still reads through the moteus plugin, not the like_keras part component.
- Undo: revert this commit and the driver_moteus commit; old entity lines are unaffected either way.
