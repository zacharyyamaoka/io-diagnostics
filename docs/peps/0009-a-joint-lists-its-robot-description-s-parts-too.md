---
type: decision
id: "0009"
title: "A joint lists its robot description's parts too, each line saying where it comes from; the description is read from a pinned export"
package: io-diagnostics
status: accepted
date: 2026-12-10
decided_by: Zach (Pendulum Milestone 1 brief: all nine parts on the joint; bolted bodies belong to the robot description); the shape and the import route by the implementing agent
supersedes:
superseded_by:
related: ["[[0008-a-joint-is-a-row-via-its-board]]", "[[0007-passive-parts-wired-under-the-board-bolted-through-the-joint]]"]
tags: [decision]
---

# 0009 · A joint lists its robot description's parts too, each line saying where it comes from

Amends [[0008-a-joint-is-a-row-via-its-board|0008]]: its "Still open" arm plate, and the rest of the pendulum's body.

## Context
Pendulum Milestone 1's last RobotDx piece: the CAN 11 joint page must list all nine parts of the pendulum. After 0008 it listed
the three its hardware folder names (driver, motor, gearbox). The other six (CAN-FD adapter, arm plate, end weight, weight
shaft, weight spacer, weight end stop) are written down in the ROBOT DESCRIPTION: `bam_robot_descriptions.pendulum.PARTS` (bam_ws
origin/main 0dc597f7c), nine robot_msgs `PartRef(part_id, role)`, importing only robot_msgs + numpy. Fixed by the brief: the
hardware folder keeps naming only the servo stack and robot_msgs' `PartUse` roles stay frozen (hwc/1), so the folder does not grow.

Two questions: how the page shows lines from two sources honestly, and how the moteus plugin's process imports the description
at origin/main (bam_ws' main checkout is a stale local main without `PARTS`; a `.claude/worktrees/` path is swept).

## Options (the import route)
- **`uv run --with "bam-robot-descriptions @ git+file:///home/bam/bam_ws@<sha>#subdirectory=..."`**: pinned, but uv fetches the
  repository into its cache (bam_ws' `.git` is 13 GB), the package's own `robot-msgs` source must then resolve beside driver_moteus'
  git pin, and every plugin start (every 300 s, 100 s budget) pays uv's resolution. Lost: heavy and fragile for nine strings.
- **A dependency in driver_moteus' own environment**: a pyproject/uv.lock change in a repo another session is editing, and it would
  tie a hardware driver to one deployment's description. Lost.
- **A pinned export under a stable path (chosen)**: `tools/export_description.py --sha 0dc597f7c` writes the package at that
  commit (`git archive`, no checkout, no network) to `~/.local/share/io-diagnostics/descriptions/bam_robot_descriptions@0dc597f7c/`,
  atomically, with an `EXPORTED.json` stamp; the plugin is given that directory (`--description-path`) and puts it first on
  `sys.path` only when it reads the parts. The sha is in the path, so the config names exactly what it reads.

## Decision
- driver_moteus: `--description-parts MODULE:ATTRIBUTE` (+ `--description-path DIR`), read lazily and only on an adapter that has a
  joint. Each entry needs `.part_id` and `.role`. The joint's assembly is the folder's lines first (as before), then each description
  part not already listed (by robotparts id), in the description's order, with its own `declared_by` (`MODULE:ATTRIBUTE (<file>)`).
  A line links to a row only when a row of the same run carries that robotparts id (the adapter, `mjbots-fdcanusb`; the board; the
  motor): matched by id because the description's roles are prose. Every other line is bolted: no row. A module that does not
  import, a missing attribute, a non-list or an entry without id/role is ONE warning on the joint (`DescriptionPartsUnreadable`),
  never a crash; the folder's lines stand. No new bus traffic; without the option the entities are byte-identical.
- Record 0.2 addendum: `AssemblyPart.declared_by` (where one line is written down when that is not its assembly's own source).
  Additive.
- Host: an assembly line that opens the device row itself (the adapter, from its joint) is cached as `"."`, never `""` (which an
  assembly reads as "no row"), so it stays a link after rebasing (`runner.relative_row` / `absolute_row`).
- Page: "Built from" gets a `from` column (hardware folder / robot description, the full source in the tooltip) and a line per
  source under the table.
- Live config (`plugins.d/moteus_servo.toml`): the two options, pointing at the 0dc597f7c export.

## Consequences
- Measured (2026-12-10): `describe` start 0.43-0.47 s with and without the options (describe never reads the description); reading
  the parts in diagnose adds 0.19-0.22 s on the CAN 11 adapter's run only. Export: 0.2 s, 14 MB, once per pinned sha.
- Moving the pin: `python3 /home/bam/io-diagnostics/tools/export_description.py --sha <new>` and change the sha in the toml's path.
  If the export is missing, the joint shows the one warning and its three folder lines.
- Tests: driver_moteus `tests/test_diagnostics_description_parts.py`; io-diagnostics `tests/test_joint_assembly.py` (record + the
  device-row link), `tests/test_pendulum_m1_pages.js` (nine lines, links resolve, bolted lines carry no link) on the re-made
  `tests/fixtures/plugins-pendulum-m1` recording (the real PARTS from the export).
- Undo: revert this commit, the moteus_servo.toml commit and the driver_moteus commit; old lines are unaffected.
