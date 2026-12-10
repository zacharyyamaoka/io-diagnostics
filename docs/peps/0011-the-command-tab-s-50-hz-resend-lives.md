---
type: decision
id: "0011"
title: "The Command tab's 50 Hz resend lives in the driver's console process, leased twice: by the page through the host and by the host through stdin"
package: io-diagnostics
status: accepted
date: 2026-12-10
decided_by: Claude (command-tab lane), inside Zach's constraint
supersedes:
superseded_by:
related: ["[[0008-a-joint-is-a-row-via-its-board]]"]
tags: [decision]
---

# 0011 · The Command tab's 50 Hz resend lives in the driver's console process, leased twice: by the page through the host and by the host through stdin

## Context

The first real Command tab (moteus, proposal 1 "Dial + modes" of `reports/command-page-moteus-2026-12-10.html`) holds a
servo in position mode while a person drags a dial. moteus obeys a position command for `servo.default_timeout_s`
(0.1 s on CAN 11), then drops to Timeout (mode 11) and ignores every command until `d stop`. So someone must resend the
current command at ~50 Hz. The dispatch brief (2026-12-10) fixed two things: "the server (or the driver process) owns
the 50 Hz resend, never the browser tab", and "closing the tab or losing the page heartbeat must end in a stop". A
second rule stands from `plugins.d/moteus_servo.toml`: moteus' dependencies live only in the driver's own uv project, so
RobotDx reaches the board out of process.

## Options

1. **The browser resends** (the mock's in-page loop). Lost: a background tab's timers are throttled to 1 Hz or frozen, so
   the board would time out for a reason the page made up, and a dead tab leaves the last command latched until the
   watchdog. The brief rules it out.
2. **The host resends**: a thread in `io_diagnostics/server.py`'s process writes one line per 20 ms to the console
   process. Lost: every resend crosses a pipe and a JSON parse in a host that is also serving the page, running
   plugins and publishing views (its GIL), so its jitter lands on the board's watchdog; and the console process would
   still need its own deadman for a host that dies mid-stream.
3. **The console process resends** (chosen): the process that already holds the driver (`Servo(..., backend=)`) keeps
   the latest streamed command and sends it every 20 ms on its own clock, next to the transport.

## Decision

The console process (`io_diagnostics/consoles/moteus_console.py`, run as `uv run --project /home/bam/driver_moteus
python ...`, so no moteus dependency enters io-diagnostics) owns the 50 Hz resend. Two leases end it:

- **page -> host**: the Command tab's telemetry poll (10 Hz) is its heartbeat. `io_diagnostics/command.py`
  (`CommandConsoles.sweep`) ends the session when no poll arrived for `grace_s` (1 s), and sends the process `stop`
  (stream off, then `d stop`), and logs `CommandStopped`. Leaving the tab, hiding it, closing it or losing the network
  all reach this one path; a closing page also posts `close` with `keepalive`, which is only faster.
- **host -> process**: the host beats the process every 200 ms over stdin while a session is open. The process stops
  the stream and sends `d stop` after 1 s without any host line, and on stdin EOF (the host died), then exits.

The tview line parser (`io_diagnostics/consoles/tview.py`) is pure stdlib and shared: the host refuses a malformed,
unknown or out-of-range line before it reaches the process; the process parses the same line again to build the
driver's `MoteusCommand`.

## Consequences

- The board's watchdog is fed from the process closest to the transport; the host's load only delays telemetry.
- A stop needs no page: a dead tab stops within ~1 s, a dead host within ~1 s.
- The console process is per entity and outlives a session by 60 s (idle, stopped), so the firmware twin keeps its
  state when a person flips between tabs; then it exits.
- What `MoteusCommand` cannot say is visible, not faked: `tnan` is sent as a 3600 s watchdog (noted in the reply),
  `d brake` / `d rezero` / `conf load` are refused as not supported by driver_moteus' API.
- Evidence: `tests/test_command_console.py` (accept, refuse unknown and out-of-range, the twin's clamps, the stop on a
  lost heartbeat, the stop on a dead host).
