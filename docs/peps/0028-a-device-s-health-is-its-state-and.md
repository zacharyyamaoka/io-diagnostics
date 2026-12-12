---
type: decision
id: "0028"
title: "A device's health is its state and diagnostics ports; a config port that publishes on change is never an error"
package: io-monitor
status: accepted
date: 2026-12-12
decided_by: dispatcher (Zach's end-to-end goal for fdcanusb 272813EF and D405 130523071221)
supersedes:
superseded_by:
related: ["[[0012-robotdx-reaches-a-part-only-through-its-like]]", "[[0016-the-owner-deployment-is-the-device-s-layout]]"]
tags: [decision]
---

# 0028 · A device's health is its state and diagnostics ports; a config port that publishes on change is never an error

## Context
2026-12-12, the stable RobotDx (:8821) on the two real devices while both streamed through their `lk start` units:

- every servo row of fdcanusb 272813EF read error `canN__current_config sent nothing in 5 s`, while its `current_state` streamed
  ~75 Hz on the recorder's Foxglove WebSocket. robot_components publishes `current_config` once at start and on a change; the
  subscriber comes later and hears nothing until like_keras latches it for late subscribers.
- the D405 read `stale, no update for 5533 s` while it streamed ~29 Hz. The subscriber named each status after the row's label,
  and the label comes from the state: a run with a silent state wrote `realsense_rgbd: depth`, the next run
  `RealSense D405 130523071221: component`. The host keeps each name's last report (`runner.JobCache` merges, by design), so the
  first names were never sent again, aged to STALE, and STALE outranks the live verdict.

## Options
1. **Keep one error status per silent port, config included** (before): a healthy device reads error forever; lost.
2. **Wait longer for config**: a component may never republish it; it only delays the false error; lost.
3. **Health = state + diagnostics (+ EXTRA_PORTS such as depth); config is said, never judged** (chosen).

## Decision
`plugins/component_subscriber.py` (`records_for`, `ports_status`, `ON_CHANGE`): every row sends, every run, exactly two statuses
under names that never depend on what arrived (`<row path or plugin>: component` and `<...>: ports`). `ports` is error
`NoPortValue` when a health port stayed silent, else ok; a silent `current_config` is a phrase in its message ("not heard
(published on change)"). `component` carries the component's diagnostics verdict, or `unknown` `NoDiagnostics` when that port was
silent, so its last verdict never lingers. When like_keras latches config for late subscribers, `subscribe` takes that value like any
other (a subscriber already gets each Out's cached latest) and the Settings form fills with no change here.

## Consequences
- A port that speaks again clears its own error on the next run; nothing goes stale while the device streams.
- The row's statuses read `can11: ports` rather than the label; the entity row keeps the label (`CAN 11`).
- The stable instance keeps its old orphaned names until it restarts (the host never forgets a name on its own).
- Proof: `tests/test_e2e_device_health.py` (committed red first), and the subscriber run against the live deployments of
  272813EF (7 components, every `ports` ok) and the D405 (`ports` ok).
