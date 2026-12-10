---
type: decision
id: "0010"
title: "A computer's parts are rows under it, hidden by default; a part that is an OS row takes that row's place"
package: io-diagnostics
status: accepted
date: 2026-12-10
decided_by: Zach (rows, hidden by default); the duplicate rule by the implementing agent
supersedes:
superseded_by:
related: ["[[0006-a-computer-s-sub-parts-are-parts-with-their-own-pages]]", "[[0007-passive-parts-wired-under-the-board-bolted-through-the-joint]]"]
tags: [decision]
---

# 0010 · A computer's parts are rows under it, hidden by default; a part that is an OS row takes that row's place

Amends [[0006-a-computer-s-sub-parts-are-parts-with-their-own-pages|0006]], which put each part flat under the Computer as
`part_of`; every structure folds a `part_of` child into its parent's page, so the CPU, GPU, drives and NICs had pages but no row.

## Context
Zach, 2026-12-10: "can you please like make the GPU, CPU, etc show up as a device under the computer? They can be hidden by
default". Two constraints from earlier rulings: one physical thing is one row, never two (the dropped USB part); nesting is
RobotDx's connection tree, never encoded in a contract. The same hardware was already drawn by the OS skeleton: the GPU's PCI
function (`AD103 [GeForce RTX 4080 SUPER]`), the NVMe drive's controller, the NICs behind `enp6s0` / `wlp5s0`.

## Options
- **Fold the part into the OS row** (the AD103 row opens the GPU page): the row would need two pages, the OS facts and the
  part's, and every page lookup is by the row's own path; lost.
- **The part as a row under the OS row**: two rows for one card; lost (one thing = one row).
- **The part takes the OS row's place, the OS row folds into it (chosen)**: paths never change, only two edges, so readings,
  statuses, history and selections stay keyed as before; the row opens the part's page and lists the PCI function as its part.

## Decision
- driver_computer reports each part `via` the Computer (its PEP 0002 amendment): a part carries its own identity, which the
  record forbids on `part_of`, and `via` makes it a row as a wired motor is via its board (PEP 0007).
- Host (`tree.merge`, `os_row_of`): a part the host's own plugin reports whose address names an OS row is re-hung there:
  `pci:<bdf>` the PCI function at that address; `net:<ifname>` the PCI function whose interface it is; `block:<name>` an NVMe
  controller whose sysfs lists that namespace (the controller is on the drive). A SATA drive's controller is on the board, so it
  matches nothing. The part goes to the OS row's parent in the OS row's place; the OS row becomes the part's `part_of`.
- API: `node.default_hidden` is true for the host's parts. web/visibility.js hides a row by default when `claimed === false`
  or `default_hidden`; same eye, same "Show N hidden", and a part with a WARN or ERROR of its own still surfaces.
- p1 (and p6 over it): a part's Connection column reads its folded PCI function's slot, width and interfaces.
- Fans: none on bam-GPU's board (IT8689, no Linux driver loaded, no `fan*_input`): the Computer's `Board: Fans` says so; no
  kernel module is loaded for it. The GPU's fans stay on the GPU's page (NVML gives a duty, no RPM): not a FAN part of their own.

## Consequences
- Tests: `tests/test_computer_part_rows.py` (host), `tests/test_computer_part_rows.js` (tree + visibility, over that scene's state,
  `tests/fixtures/computer-part-rows-state.json`).
- Evidence: `reports/media/computer-parts/rows-hidden.png`, `rows-shown.png`, `gpu-row-page.png` (gitignored media).
- Undo: revert this commit and driver_computer's `via` commit; parts fold into the Computer's page again.
