---
type: decision
id: "0023"
title: "The State tab is a tree plus a plot pane; Configuration is split live / after-restart from the record's applies field"
package: io-monitor
status: accepted
date: 2026-12-11
decided_by: "AI default (the babble round's splice) on Zach's brief; his to overrule"
supersedes:
superseded_by:
related: ["[[0017-every-part-s-page-shows-the-same-five]]", "[[0018-a-device-s-page-and-utilities-come-from]]", "[[0012-robotdx-reaches-a-part-only-through-its-like]]"]
tags: [decision]
---

# 0023 · The State tab is a tree plus a plot pane; Configuration is split live / after-restart from the record's applies field

## Context

Zach, 2026-12-11, asking for State and Configuration tabs that are the same for every part (the babble round's brief,
`reports/state-config-proposals-2026-12-11.html`):

> "to avoid having to custom roll new things for each custom thing ... very, very standard"

State: a tview-style developer view, the current value of every field with an optional sparkline, any field into a bigger graph.
Configuration: a NESTED tree (a moteus c1 has 2116 settings), split between the settings that apply live and those that need a
restart, which the hardware declares ("the hardware can kind of define what those ones are").

Before this, a component-backed part (the moteus servo page) drew its contract page's panels: a "Health" chart, a flat "Now" table
and a flat Settings form. Only the fields the contract's page named were visible; nothing said whether a setting applies at once.

## Options

Five prototypes on the same fixture (the real 2116-key c1 dump, synthetic State), scored on the round's weighted criteria:

- **V1 tview workbench** (92.0): a dot-path tree with value, unit, a sparkline column and a +/× plot button on the left, a plot pane on
  the right you add fields to. Won State: it is the tview ask, and comparing two fields needs one chart, not one per row.
- **V2 folder list, unfold in place** (92.0): calm, one column; Configuration as two top-level sections, "Applies live" and "Applies
  after a restart", folded trees with counts and badges, inline edit, a sticky bar only while something is pending. Won
  Configuration: the live / restart split is the first thing you see, not a pill per row. Its State (a chart unfolds under the row)
  lost to V1's pane: two fields cannot share it.
- **V3 Miller columns** (lost): good for deep paths, poor for scanning values; its **go-to-path box** (prefix suggestions, Enter
  jumps) is kept, in both tabs.
- **V4 changes first** (lost, ranked last): exception lanes over a folded tree; strong for review, but the tree a developer works in
  came second and the page changed shape with the data.
- **V5 object inspector + command line** (lost): devtools-like; the command line duplicates the Command Panel (PEP 0017 keeps command
  surfaces off this page). Its **fuzzy dot-segment search** ("pid kp" -> `servo.pid_position.kp`) is kept, in both tabs.

Where live / restart comes from:

- a host list of keys per driver: lost, it is a per-driver special case and goes stale (Zach: the hardware declares it);
- **the config record says it** (`applies: "live" | "restart"`, absent = live): chosen. Additive under record revision 0.2, like the
  editing fields of §8, so an older host ignores it and an older driver reads as all-live.

## Decision

The entity page's default detail layout is **d7** (`io_diagnostics/web/detail/d6.js` registers it; the drawing is
`io_diagnostics/web/detail/state-config.js`): d6's page with State drawn as V1's tree + plot pane and Configuration as V2's two sections,
with V3's go-to-path and V5's fuzzy search in both. d6 stays one pick away in the bottom-right Prototype picker. The five tabs (PEP
0017) are unchanged.

The config record gains `applies` (`contract/record.py` `Config.applies`, validated against `CONFIG_APPLIES`); the host passes it
through (`io_diagnostics/entity_state.py` `config_rows`, absent -> `"live"`); the component subscriber
(`plugins/component_subscriber.py` `config_lines`) turns a component's `current_config` into config records, each field's `applies`
taken from robot_components' declared tier (`header.meta["apply"]`: live / restart / fixed, fixed reading as restart).

Everything is drawn from records, never a driver or key name: State from `state` Measurements (`/api/v1/values`) or every field of
the contract `reading` (`/api/v1/reading`, all plottable fields asked for), Configuration from the `config` records plus any
contract settings field no record carries. Editing is the §8 edit session unchanged (`detail/d6-rows.js` owns the token, heartbeat,
writes, safety second confirm and their answers; this view draws them inline). "Save & restart" saves, then runs the part's own
standard `reboot` utility through Utilities (its dry run and confirm), and is offered only when the part has one.

## Consequences

- A part shows every field it reports, in folders, without a contract page change; 2116 settings stay fast (folded by default, 100
  rows per folder at a time, 400 at most under a search or filter).
- The split is only as good as the driver's declaration. Today `driver_moteus` (through `robot_components.ServoComponent`) declares
  its three ServoSettings fields `live` and nothing else, so on the real servo page "Applies after a restart" is empty and says the
  driver declares none. The restart split shows only on the fixture (`tests/fixtures/plugins-state-config`, a stand-in rule list).
  **Driver change needed:** driver_moteus' part config should declare its boot-time keys (`id.*`, `can.*`, `clock.*`,
  `servo.pwm_rate_hz`, `servo.adc_*_cycles`, `aux*.pins.*.mode`, encoder source types, `drv8323_conf.*`) in
  `current_config.header.meta["apply"]` as `restart`, and expose its full `conf enumerate` as config fields.
- "Saved but not yet restarted" is not knowable from the record (only `value` vs `stored`); a restart setting reads pending while
  it is unsaved. A driver that reports what is running vs what is stored at boot would make it exact.
- Older suites that test d6's own State / Configuration pin d6 like a person's picker would (`tests/pin_layout.js`).
- Evidence: `tests/test_state_config_splice.js` (real host, real page, the component twin too), `tests/test_state_config_model.js`,
  `tests/test_state_config.py` and `tests/test_component_plugin.py` (`applies` through the host and the subscriber); screenshots
  in `reports/media/state-config-splice-2026-12-11/`.
