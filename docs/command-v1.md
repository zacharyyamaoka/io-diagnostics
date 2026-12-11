# The Command tab (v1)

*Since 2026-12-11 (docs/peps/0017) the console is not on the entity page at all: every part shows the same five tabs, and Utilities
lists an **Open Command Panel** row that opens `web/command/index.html?path=<part>` in a tab of its own (the same `IOCommandTab`
mount, plus the contract's command forms). The session starts when that page opens and ends when it closes. "The Command tab"
below means that page.*

A device's Command tab drives it from the entity page: **the device's own GUI on the left, a console you type into on the
right**, a draggable boundary between them (remembered; double-click resets). Every GUI action prints, in the console, the
exact line it sent, tagged `GUI`, so the GUI teaches the syntax. The first one is the moteus servo's, proposal 1 "Dial +
modes" of `reports/command-page-moteus-2026-12-10.html`, with proposal 2's jog keys and saved positions, a signal generator
(Step | Square | Sine | Chirp) and a **commanded vs measured** strip (Zach, 2026-12-10). Proposal 3's step-response scope
sits behind a Tune button, not built yet. Why the resend lives where it does: [PEP 0011](peps/0011-the-command-tab-s-50-hz-resend-lives.md).

## Who declares it

A plugin declares a console next to its verbs (`plugins.ConsoleSpec`); no console, no tab:

```toml
[console]
command = ["uv", "run", "--quiet", "--project", "/home/bam/driver_moteus", "python", "{root}/io_diagnostics/consoles/moteus_console.py"]
entities = ["can/*"]          # entity paths under the device, segment by segment
backend = "firmware_twin"     # or "real"; no default (driving hardware is a word in this file)
panel = "servo"               # web/detail/command.js registers it (window.IOCommandPanels)
verbs = "moteus"              # web/detail/verbs/moteus.js: the console's completion, hints and help
images = { "mjbots-moteus-c1" = "/path/to/a/board_dump.cfg" }  # optional, per board type: overrides the driver's own dump
syntax = "tview"              # io_diagnostics/consoles/<syntax>.py: the host's parser (default tview)
serial_flag = "--fdcanusb"    # the flag that names the device's serial to a real console (default --fdcanusb)
serial_from = "device"        # which serial: "device" (the skeleton's USB serial, default) or "identity" (the row's identity.serial_number)
```

`serial_from = "identity"` (the RealSense, lane camera-routes): the USB serial is not the RealSense serial, and with two D435s on one
host only the RealSense serial opens the right one. The driver's diagnose pairs them (driver_realsense `match_sdk`: physical port or
an exact serial, never by elimination) and reports the RealSense serial as the row's `identity.serial_number`; the host hands the
console that, on a twin too (so two twins are two cameras). The real console resolves it with driver_realsense's own
`device.select_device` (d4d98f4: RealSense serial, USB serial, port...; pairs only through the SDK's physical_port and sysfs, refuses
none or two); an unpaired row falls back to its USB port. Before Start, `cam.conf_*` and the ready's option table go to the idle
camera (`device.open_device`: its sensors, no pipeline). Proof: `tests/test_camera_routes.py` (twins, and the driver's fake SDK).

`entities = ["."]` is the device row itself (a camera is its own entity). The host also puts the device's USB id in the console's
environment (`IO_DIAGNOSTICS_USB_ID=8086:0b5b`): a RealSense's product id is its model.

The host starts `<command> --entity <rel> --device <id> --backend <backend>` (`--fdcanusb <serial>` for real) once per
entity, in the driver's own env: no driver dependency enters io-diagnostics. `plugins.d/moteus_servo.toml` ships
`backend = "firmware_twin"`; the real path exists but has not been run on hardware.

The board type goes along too: `--model-id <robotparts id>` (the entity's `identity.model_id`, what the driver read off the
board) and, on the firmware twin, `--image <dump>` when `images` names a dump for that id. Without one the moteus console takes
driver_moteus' own dump of that board type (`conf_table.image_for_model`): a moteus c1's twin starts from a real c1's
`conf enumerate` (2 A, Kv 157.474 for its GIM4305, no servopos bounds), an r4.11's (or an unknown board's) from the r4.11 dump;
`open`'s `info` says which (`model_id`, `image`) and the Activity line reads "firmware twin as mjbots-moteus-c1". WHY the driver's
(2026-12-10, lane fivebar-wire): driver_moteus ships one dump per board type since 0b46df4, so the plugin's `images` line and
this repo's copy of the c1 dump are gone; `images` stays for a dump of one's own.

## The endpoint

`POST /api/v1/command`, page-only like `/act` (the `X-IO-Diagnostics: ui` header, same origin, a JSON body). `op`:

| op | body | answer |
|---|---|---|
| `open` | `path`, `confirm: true` | `token`, `grace_s`, `backend`, `info` (bounds, gains, the board's conf keys, the torque the current limit allows) |
| `line` | `path`, `token`, `line` | `reply` (the board's lines: `OK`, a value, `ERR ...`, `# notes`) |
| `stream` | `path`, `token`, `line` (a `d pos`), `hz` | `reply`; the console process resends the line every `1/hz` s until replaced or stopped |
| `poll` | `path`, `token`, `since` | `samples` after `since` (50 Hz: `t`, `pos`, `vel`, `tq`, `mode`, `fault`, `cpos`, `cvel`, `target`, `maxtq`, `timeout`, `stream`, `rt`), or `{note}` items |
| `stop` | `path` (token optional) | stream off, then `d stop`. **Never refused for want of a session.** |
| `close` | `path`, `token` | stream off, `d stop`, session over |

A refusal is a 200 with `refused` (`UnknownCommand`, `BadArgument`, `OutOfRange`, `NotSupported`, `ConfirmRequired`,
`Gated`, `ConsoleFailed`); a dead session is 403 `NoCommandSession`.

**The lease.** The page's 10 Hz `poll` is its heartbeat. One second without one ends the session: the host sends the
console `stop` and logs `CommandSessionEnded` (closing, hiding or leaving the tab all land here; leaving also sends `close`
at once). The host beats the console process every 200 ms; the process stops the board itself after 1 s without a host
line, and on stdin EOF.

## The console's lines (moteus)

tview's syntax, in the board's units (output revolutions, rev/s, N.m), parsed by `io_diagnostics/consoles/tview.py` in
the host (refused there) and again in the console process:

- `d pos <pos> <vel> <max_torque> [p d i f t v a b]`, `d stop`
- `conf get <key>`, `conf set <key> <value>` (RAM; twin only; Save is the Configuration tab's), `conf enumerate`
- `tel get servo_stats | servo_cmd`, `tel list`
- `gen step|square|sine|chirp <amplitude rev> <frequency Hz> <max_torque> [c<centre rev>]`, `gen stop`: this console's
  own verb, a signal the console process streams as `d pos` at 50 Hz (centre: where the joint is)
- typed only in the page: `help`, `clear`

Stricter than the board, each a refusal: an unparsable motion number, `inf`, a negative gain scale, a max torque <= 0, a
position past +-32768 rev. Not in driver_moteus' API yet, refused with the reason: `d brake`, `d rezero`, `conf load`;
`conf write` is the Configuration tab's. `tnan` is sent as a 3600 s watchdog (the lease still stops it).

## The page

- `web/detail/console.js` (`IOConsole.create`): the console every device reuses: input, history, Tab completion, live
  hint, output, GUI echoes, and the POST of a typed line. It knows nothing about a device.
- `web/detail/verbs/<device>.js` (`IOConsoleVerbs[<name>]`): a device's completion tree, hint and help. Never code in console.js.
- `web/detail/command.js` (`IOCommandTab`): the frame (session, poll, the split, STOP / Esc) and the panels
  (`IOCommandPanels`): `servo` = status strip, the commanded-vs-measured strip (target vs measured position, the board's
  trajectory, torque against the command's max torque and the current limit, last 5 s), the dial and modes, the signal
  generator, jog, saved positions.
- `web/detail/command-cameras.js`: the cameras' panels, `gimbal` and `probe` (below). A panel may also name its `greeting`,
  `stopLine` (what STOP echoes), `lostNote`, `frames(m, frames)` (fetch the pictures the poll names) and `reply(m, answer)` (take
  machine lines out of a reply before the console prints it).

## The cameras (2026-12-10)

Each syntax module (`io_diagnostics/consoles/<syntax>.py`, stdlib, shared by the host and the console process) gives `parse`,
`Refused`, `STREAM_VERBS` (lines the page may stream; none for a camera) and `SIGNAL_VERBS` (lines the console turns into its own
stream, logged once). Camera consoles share `consoles/camera_console.py`: a 10 Hz loop, the same JSON lines as moteus' plus
`{"frame": {"name", "jpeg_b64", ...}}`, pictures at 5 Hz only while the host beats (a session nobody watches keeps no camera busy).

**OBSBOT** (`plugins.d/obsbot_ptz_camera.toml`, `syntax = "obsbot_agent"`, panel `gimbal`): proposal A "Aim the picture" of
`reports/command-page-obsbot-2026-12-10.html` with proposal C's saved views. The lines are the agents' (`obsbot-agent` / `obsbot-net`):
`status`, `snapshot`, `goto [--pan] [--tilt] [--zoom]`, `look left|right|up|down [--degrees N]`, `zoom in|out|N`, `center`,
`center-on --x --y` (a pixel of the 1920×1080 picture), `scan [--steps --span --tilt]`; degrees, +pan right, +tilt up. Every move
goes through driver_obsbot's camera API, which clamps at the stops (the reply says which axis held). The strip and plot show where
the gimbal **is** beside what it was **told**. Click the picture = `center-on`, scroll = `zoom N`, the pad = `look`, a saved view
(kept in the page per entity) = its `goto` line. STOP holds the gimbal where it is and ends a scan.

**RealSense** (`plugins.d/intel_rgbd.toml`, `syntax = "rs_probe"`, panel `probe`): proposal B "Probe the frame" of
`reports/command-page-realsense-2026-12-10.html` with A's Start / Freeze / Hardware reset. The lines are driver_realsense's own calls:
`cam.start()`, `cam.stop()`, `cam.hardware_reset()`, `f = cam.capture()` (freeze), `f = None` (follow the stream), `cam.conf_get`,
`cam.conf_set`, `cam.conf_options()`, `cam.read_back()`, and this console's helpers `f.point(u, v)`, `f.roi(u0, v0, u1, v1)`,
`f.depth_m[v, u]`. Nothing streams until Start; STOP, leaving the tab and 1 s without the host stop the stream. Click the frame =
`f.point`, drag = `f.roi`, the depth knobs = `cam.conf_set`. The strip shows what the device used for the frame on screen.

**An OBSBOT on another computer** (`plugins.d/obsbot_door.toml`, lane camera-routes): the same console and panel, its camera the
other computer's obsbot-net LAN door (`obsbot_console.py --door`, `consoles/obsbot_door.py`), the address in the plugin's env
(`OBSBOT_NET_TCP`). Same lines, same moves, pictures passed through as the box's JPEGs; the strip's pill says `real camera · LAN door`
and the greeting names the computer. Details and the real check: `docs/remote-parts.md`.

Both ship `backend = "real"` (Milestone 1, plug in and command), NOT RUN on hardware yet; proven on the firmware twins:

```bash
cd ~/io-diagnostics && env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run python io_diagnostics/cli.py serve --machine tests/fixtures/plugins-command-cameras/machine.json --plugins tests/fixtures/plugins-command-cameras --port 8841 --no-udev
```

The fixture's RealSense also has an editable Configuration: every option read and written through the driver's twin
(`conf_set`: its range refusals and step snapping), reset to the default (a RealSense keeps options in RAM: nothing to Save).

Run it on the firmware twin (nothing opens a port):

```bash
cd ~/io-diagnostics && env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run python io_diagnostics/cli.py serve --fixture F1 --plugins tests/fixtures/plugins-command --port 8871 --no-udev
```

then open `http://127.0.0.1:8871/?sel=host%2Fusb1%2Fport-1-3%2Fusb-1-3%2Fcan%2F11&page=command`.
