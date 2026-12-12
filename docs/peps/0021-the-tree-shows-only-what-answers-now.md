---
type: decision
id: "0021"
title: "The tree shows only what answers now"
package: io-monitor
status: accepted
date: 2026-12-11
decided_by: Zach
supersedes:
superseded_by:
related: ["[[0010-a-computer-s-parts-are-rows-hidden-by-default]]"]
tags: [decision]
---

# 0021 · The tree shows only what answers now

## Context

Zach, 2026-12-11, looking at the Devices tree ("1-DOF test rack · 0/2 adapters · 0/13 boards · 1/2 cameras" on top, a Hikrobot
line-scan camera, a CHNSpec camera and "Halogen lamps" under bam-GPU, "? 2 ⚠ 2" in the header):

> "forget anything about robot description ... I literally just want the most basic thing, which is just like plug in the devices,
> and I just want to see them, communicating, connected back to me."

> "I see all these random things that are not even connected or on this computer at all ... like the Haiku robot thing certainly is
> not on this computer ... I definitely want to get rid of all that expected stuff. We just want to show what is actually plugged in
> at the moment."

The tree had five sources of rows and lines that nothing on this PC was answering:

1. the rig file (`~/.config/io-diagnostics/expected.toml`): a rig row per rig with its "n/m" counts, ExpectedAbsent / RetiredDevice
   lines, gearbox-ratio checks, and `IO_DIAGNOSTICS_EXPECTED` telling each driver which boards to report as missing;
2. its composites (the robot-description layer, docs/composition-v1.md), drawn as rows under the Computer;
3. "expected, not on USB" and "Recently seen" lines on the Computer from the seen-devices memory and plugin describes;
4. rows remembered from an earlier session (the roster's ledger) and boards that went silent ("CAN 15 stopped answering");
5. three firmware twins of the hyper box's parts (`plugins.d/driver_hikrobot.toml`, `driver_chnspec.toml`, `driver_iot_relay.toml`),
   drawn under THIS Computer although the hardware is on another machine.

The 2026-11-09 "Connected only" plug button hid (4) on the page only, was off by default, kept the rig row (it groups live rows) and
left the header counts and the chip counting what it hid.

## Options

- **A page filter, on by default** (flip the plug button's default): cheap, but the header counts, the chip, the roll-ups and the
  `/api/v1/*` answers would still count and point at rows nobody sees, and the drivers would still be told what to expect.
- **Delete the expectation features**: loses the rig view Zach built on 2026-10-23 and the remembered-rows rule of 2026-10-24.
- **The host builds the tree from what answers, with the expectation view an off-by-default setting** (chosen).

## Decision

`settings.toml` gains `show_expected` (default false; the page's View options switch "Expected setup"; `POST /api/v1/settings
{"show_expected": true}`), and `Host.show_expected` reads it. Off:

- `Host.shown_setup` is an empty setup: no rig row, composite, ExpectedAbsent, RetiredDevice or ratio check, an empty
  `IO_DIAGNOSTICS_EXPECTED`, `expected_setup.rigs == []`, `composition.composites == []`. Edits (Expect / Forget / Retire) still
  read and write the real file (`Host.setup`).
- `Host._absent_rows` returns nothing, and the roster's "stopped answering" lines are not posted.
- `tree.not_answering` drops every driver row whose presence is stale (remembered, or silent since), and the rows under it, before
  the rows are summarized (`tree.without`), so roll-ups, header counts, attention and the chip agree with what is drawn. An OS row
  (what the OS enumerates: USB, PCI, net, tty, video) is always kept.
- The three firmware twins ship `enabled = false`; `serve --enable driver_hikrobot` (etc.) runs one for the part pages.

A hand-built `Host` (tests, fixtures, `--machine`) keeps `show_expected=True` so the suites written for the expectation view still
read it; the live host (`make_host`) reads the setting.

## Consequences

- A device unplugged at runtime leaves at the next refresh (udev wakes it), one plugged in appears with it, without a restart; a CAN
  board that stops answering leaves when its presence goes stale. Both in `tests/test_observed_only.py`.
- The ? / ⚠ / ✖ counts are about present devices only. What still shows on bam-GPU on 2026-12-11: fdcanusb 12038DC8 "?" (no
  deployment reads it), and errors on devices whose like_keras deployment speaks an older robot_msgs.
- `dora_netbelt` (a check of the belt node on the hyper machine, a line on the Computer, not a row) is unchanged.
- Undo: `show_expected = true` in settings.toml or the switch; `enabled = true` in a twin's declaration.
