---
type: decision
id: "0017"
title: "Every part's page shows the same five tabs"
package: io-diagnostics
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes: "[[0005-robotdx-draws-every-part-s-page-from-its]]"
superseded_by:
related: ["[[0005-robotdx-draws-every-part-s-page-from-its]]", "[[0011-the-command-tab-s-50-hz-resend-lives]]", "[[Decisions/robot_models/0007-page-described-as-data|robot_models 0007]]"]
tags: [decision]
---

# 0017 · Every part's page shows the same five tabs

Supersedes PEP 0005's **tab rule only** ("each Section of the contract page is a tab, replacing State"). Everything else in 0005
stands: the page as data in the plugin's `describe`, the `reading` record, one renderer per panel kind, the Computer's parts and
their roll-up.

## Context
PEP 0005 (2026-12-10) turned each Section of a part's contract page (robot_models `interfaces/pages.py`) into a top-level tab of
its own, right after Diagnostics, and dropped State. So the tab bar differed per part type: a camera read
`Diagnostics · Stream · Frame · Settings · Configuration · Log · Utilities`, a NIC `Diagnostics · Network interface · …`, the
Computer `Diagnostics · Overview · Clock · Filesystems · Settings · Configuration · Log · Utilities · Processes`, a moteus board
`Diagnostics · State · Settings · Configuration · Log · Utilities · Command`. That broke three things that were already settled:

- docs/state-config-v1.md §1: each tab holds one kind of record (State = live values, Configuration = settings). A contract
  "Settings" tab sat next to Configuration, two places for the same thing.
- docs/state-config-v1.md §7: the tab is remembered per entity kind, so another board opens on the same tab. With per-type tab
  ids (`page-2` is Filesystems on the Computer and Settings on a camera) the memory pointed at different things or nothing.
- Where to look: the place a value lives moved from part to part.

Zach, 2026-12-11: "My initial instinct was that we should have the exact same tabs basically for each thing, so I always know
where to look... I feel like that's an anti-pattern."

## Options
1. **Per-section tabs (PEP 0005, lost).** The contract decides the tab bar. Like Windows Device Manager's property sheet, whose
   tabs change with the device class (Driver, Power Management, Advanced, ...): every device looks different, and a person learns
   each class's layout. Loses on "always know where to look", on tab memory per kind, and duplicates Settings beside Configuration.
2. **The same five tabs, the contract's Sections as headed blocks inside them (chosen).** Like Home Assistant's device page, a
   fixed layout (Controls, Sensors, Configuration, Diagnostic, Activity) whatever the integration: the integration decides what
   goes in each card, never which cards exist. The contract still owns what is shown; RobotDx owns where.
3. **Sub-tabs inside State.** A second tab row under State, one per Section. Lost: it re-creates the per-type bar one level down,
   and the Settings / Command Sections would still sit under State.

For the command surface (the Command console of PEP 0011 and the contract's command-form Sections), a second choice:

a. **Inline in Utilities** (the first cut of this record, lost): the console as Utilities' first block behind an "Open the console"
   button, the command forms as blocks under it. Zach, 2026-12-11, on drawing the command form in Utilities: it should be a
   launcher that opens the command surface on its own, which "helps keep robotdx even more light weight which is ideal!". The
   entity page then carries a console process, a 50 Hz resend and a session that takes the board inside a read-mostly view.
b. **A launcher row in Utilities, the surface on a page of its own (chosen).** "Open Command Panel" sits in the actions list like
   any other action, with its danger class, and opens `web/command/?path=<part>` in a new tab.

## Decision
The tab bar is always `Diagnostics · State · Configuration · Log · Utilities`, in that order, for every entity, with or without a
contract page (`web/detail/d6.js` `tabsFor`, a WHY comment there). An empty tab still shows, with its empty-state line.

- **Where a Section goes** (`web/detail/contract-page.js` `placeOf` / `sectionsIn`): settings forms only → Configuration, as a
  headed block above the tab's own rows; command forms only → the Command Panel (below), never inline; anything else (values, plots,
  streams, links, mixed) → State. A Section of Custom panels only, none of which RobotDx has a plugin for, draws no block (0005's skip rule).
- **State** stacks the State Sections as headed blocks (the Section title the heading), then a driver's own tabs (describe `tabs`,
  the Computer's Processes) as more blocks, with a jump list at the top from two blocks on. The page's note ("Computer page ·
  contract compute · read 1 s ago") is drawn once above them. Without a contract page State is the live values as before.
- **Utilities** is the actions table, plus one launcher row, **Open Command Panel**, when the part has a command surface: its
  plugin declares a console (`node.command`) or its contract page has a command-form Section. Its danger class is that Section's
  side effect, else "makes hardware move"; no command surface, no row. It opens the **Command Panel**, `web/command/index.html`
  (`?path=<part>`), in a tab of its own: the same Command console mount (`IOCommandTab`, detail/command.js, docs/command-v1.md)
  and the same contract renderer for the command forms; no second implementation. The console's session starts when that page
  opens and ends when it closes (command.js closes on pagehide). The contract's own "Command" Section is not drawn there when the
  console is (a read-only form of what the console sends). No other heavy interactive surface was found on a part's page: the
  camera streams in State are display only.
- **Live data:** while State shows, `/api/v1/reading` is polled once a second with the plotted fields of **all** State blocks (one
  request either way, the reading is one per entity; a block scrolled into view already has its line). Each block is patched panel
  by panel, so a stream panel's MJPEG `<img>` is not reconnected every second.
- **URLs and memory:** `?page=` and the per-kind memory take the five ids. A removed id (`page-N`, `processes`, a section id) opens
  State; `command` opens Utilities, where the launcher is (a page cannot open a tab without the person's click).

## Consequences
- Every part reads the same; a new contract Section shows up as a block in the right tab with no RobotDx change (0005's promise
  kept). Per-kind tab memory works again across kinds and types.
- A long State (the Computer: Overview, Clock, Filesystems, Processes) scrolls instead of switching; the jump list is the fast way.
- The entity page stays light: nothing on it opens a console or takes a board. The Command console is one click further away
  (Utilities, then Open Command Panel) and lives in its own browser tab, so it can sit beside the part's page.
- Tests: `tests/test_fixed_tabs.js` (every entity of four fixtures shows exactly the five; old ids fall back; the jump list measured;
  the poll starts and stops with State; the launcher on a servo and not on a camera or a NIC, and the Command Panel it opens);
  `tests/test_contract_pages.js`,
  `tests/test_three_parts_pages.js`, `tests/test_fivebar_parts_pages.js`, `tests/test_conveyor_part_pages.js`,
  `tests/test_pendulum_m1_pages.js`, `tests/test_entity_page.js` moved to the five-tab rule.
- Evidence: `reports/fixed-tabs-2026-12-11.html` (before/after for a camera, a NIC, a servo and the Computer).
- Undo: `git revert` the commit; PEP 0005's per-section tabs come back.
