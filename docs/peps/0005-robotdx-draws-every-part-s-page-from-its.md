---
type: decision
id: "0005"
title: "RobotDx draws every part's page from its contract's page description with one renderer per panel kind; the Computer nests its parts and rolls their health up"
package: io-diagnostics
status: accepted
date: 2026-12-10
decided_by: Zach
supersedes:
superseded_by: ["[[0006-a-computer-s-sub-parts-are-parts-with-their-own-pages]]", "[[0017-every-part-s-page-shows-the-same-five]]"]
related: ["[[Decisions/robot_models/0007-page-described-as-data|robot_models 0007]]"]
tags: [decision]
---

# 0005 · RobotDx draws every part's page from its contract's page description with one renderer per panel kind; the Computer nests its parts and rolls their health up

## Context
Zach, 2026-12-10 (robot_models architecture session, settled): "describe the page, don't draw it". robot_models PEP 0007 puts a
page description beside every contract (SERVO, the cameras, the new COMPUTE); each viewer draws it. Zach also wants the
Computer as a nested tree (CPU, Memory, each GPU, fan, disk, NIC, clock, USB buses), plug-and-see. Until today the computer
plugin kept every check flat on the Computer on purpose: an entity page lists only its own records, so a status moved onto a
part left the Computer's list and its row read OK while a part was ERROR (tests/test_computer_parts.py, 2026-11-10).

## Options
1. **A RobotDx page per part type** (today's driver tabs, hand-written): N viewers x M types drift; lost.
2. **Import robot_models in RobotDx** and read `contract.page` directly: binds the host to one robot_models version and breaks
   the plugin boundary (the host never imports a driver or its libraries); lost.
3. **The page as data in the plugin's describe, the data as `reading` lines, one renderer per panel kind** (chosen).
   For nesting: (a) keep checks flat (lost: no part pages), (b) nest and let the worst-below hint carry health (lost: a hint is
   advisory, the Computer's own list would read OK), (c) nest AND a `Parts` roll-up status with `caused_by` (chosen).

## Decision
`contract/record.py` gains `Reading` (record `reading`, 0.2 addendum); `runner.JobCache` keeps the latest per entity and two
minutes of past; `Host.node` answers `contract_page`, `GET /api/v1/reading` the plotted series (`entity_state.contract_page`,
`reading_series`); `web/detail/contract-page.js` is the one renderer (panel kinds values, plot, stream, children, link,
settings_form, command_form, custom), and `detail/d6.js` shows each section as a tab after Diagnostics, replacing State. Custom
panels without a RobotDx plugin are skipped, standard ones never dropped; side effects show as the danger class; units convert
at display only (angles in degrees). The Computer runs `/home/bam/driver_computer` (plugins.d/computer.toml): its checks land
on their parts and `<host>: Parts` rolls them up (worst level, a line per part not OK, `caused_by`). `Host._owning_job` lets the
host's plugin own the entities it reports below the host row.

## Consequences
- A new contract field on its page shows in RobotDx with no RobotDx change; SERVO and CAMERA_RGBD pages already draw (fixture
  tests/fixtures/plugins-contract-pages, tests/test_contract_pages.js).
- Two names for two things: the skeleton's `host/usb1` bus row (connection tree) and the Computer's `host/usb_buses/usb1` part
  (its periodic bandwidth, from COMPUTE). Kept apart on purpose (PEP 0007: the trees never merge).
- The page never writes: forms are read-only until a page-driven act is designed with its gates.
- Docs: docs/contract-pages.md. Evidence: reports/media/compute-pages/*.png.
- Undo: revert the commits; `plugins.d/computer.toml` back to `plugins/computer` restores the flat layout.
