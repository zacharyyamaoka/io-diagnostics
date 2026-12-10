---
type: decision
id: "0006"
title: "A computer's sub-parts are Parts, each drawn with its own contract's page; RobotDx keeps the connection tree, pages never nest"
package: io-diagnostics
status: accepted
date: 2026-12-10
decided_by: Zach
supersedes: "[[0005-robotdx-draws-every-part-s-page-from-its]]"
superseded_by:
related: ["[[Decisions/robot_models/0009-a-computer-s-sub-parts-are-parts|robot_models 0009]]", "[[Decisions/robot_msgs/0004-device-addresses-are-a-sum-type-over-transports|robot_msgs 0004]]"]
tags: [decision]
---

# 0006 · A computer's sub-parts are Parts, each drawn with its own contract's page; RobotDx keeps the connection tree, pages never nest

Supersedes only the nesting half of [[0005-robotdx-draws-every-part-s-page-from-its|0005]] (the Computer's parts under
grouping rows, reached through `Children` panels and `compute/...` sub-pages). 0005's renderer, `reading` record, live series and
`Parts` roll-up stand.

## Context
Zach, 2026-12-10: "the computer driver should basically just work like any of the other drivers. the computer is a part just
like any of the other parts. and really the computer also has its sub parts, RAM, GPU, etc each of these are actually their own
Part. with their own page and everything."

robot_models 0009 split COMPUTE: it keeps only the machine itself (ComputerState), and CPU, MEMORY, GPU, FAN, DISK and
NETWORK_INTERFACE are contracts of their own, each with its own page; the `Children` panel kind is gone from `interfaces.page`.
robot_msgs `DeviceAddress` gained `cpu:`, `memory:`, `pci:`, `block:`, `hwmon:<chip>/<ch>`, `net:` and `host:` keys.
driver_computer now reports each part flat under the Computer with that key as its `hardware_id`, and USB bandwidth as one
status per OS bus (`usb<N>: USB Bandwidth`, path `usb<N>`).

## Decision
- A sub-part is a Part with its own contract, its own entity, its own reading and its own page. RobotDx draws it with the same
  generic renderer as every other part. No sub-pages, no page that lists another entity.
- The `children` panel kind leaves `web/detail/contract-page.js`; `children` leaves `contract/record.py` `Reading` (0.2
  addendum revision; an old line carrying it still reads, open world) and `entity_state.contract_page` / `reading_series`.
- `contract_page.contract` is the page's key (a page is keyed by its contract): a GPU of the Computer reads "contract gpu".
- A part may carry a `hardware_id` when it has an address of its own; its `identity` still belongs to the physical parent
  (`validate`, docs/diagnostics-record-v0.md).
- How parts connect (PCIe slot, fan header, NVMe, NIC, USB bus) is RobotDx's tree, from `entity` edges and the OS skeleton.
  Contracts and pages never encode it. So USB bandwidth lands on RobotDx's own `host/usb<N>` row: one usb1 row, not two.
- The Computer keeps `<host>: Parts` (worst level, a line per part not OK, `caused_by`), computed in the driver from its parts'
  statuses. RobotDx needs nothing from the pages for it.

## Consequences
- 0005's "two names for two things" (`host/usb1` and `host/usb_buses/usb1`) is gone: one bus, one row.
- A header stamp on a page reads as a date and time (it read "20797 d 17 h" as a duration).
- `plugins.d/computer.toml` keeps its command (`/home/bam/driver_computer`): correct once driver_computer's `computer-parts`
  lands; until then `tests/test_computer.py` (declaration sync) and `tests/test_contract_pages.js` need
  `IO_DIAG_DRIVER_COMPUTER` (and `IO_DIAG_DRIVER_PYTHON` for the JS test) pointed at that branch.
- Docs: docs/contract-pages.md "The Computer". Evidence: reports/media/computer-parts/*.png.
- Undo: revert the commit; with driver_computer's main the 0005 nesting comes back.
