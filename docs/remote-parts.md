# Parts on another computer: the hyper box's cameras and lamps

*2026-12-10, lane three-parts. Hardware was off; every row below runs on its driver's firmware twin.*

## What ships

| part | declaration | driver | tonight | real route |
|---|---|---|---|---|
| Hikrobot MV-CL043-A1GC line-scan camera | `plugins.d/driver_hikrobot.toml` | driver_hikrobot (CAMERA_RGB page) | twin under THIS Computer | **none yet**: the camera is on the Windows hyper box |
| CHNSpec FS-19S hyperspectral camera | `plugins.d/driver_chnspec.toml` | driver_chnspec (CAMERA_HYPERSPECTRAL page) | twin under THIS Computer | **none yet**: on the hyper box |
| workcell lamps (8 halogens on a relay) | `plugins.d/driver_iot_relay.toml` | driver_iot_relay (LIGHT page) | twin under THIS Computer | exists: HTTP to bam_relay's server on the box |
| the cell's sorting belt | `plugins.d/moteus_servo.toml` (`--conveyor 51`) | driver_moteus (CONVEYOR page) | proved on driver_moteus' fake bus (fixture) | the 12038DC8 fdcanusb, once board 51 is expected on it |

Each declaration is a copy of the driver's own `robotdx/<name>.toml` with the lines that differ marked `TWIN`. The cameras' drivers
claim `host:DESKTOP-E5OEN5S` (the hyper box); here `matches = ["host"]` puts the twin under this host's Computer instead, and its
`open` check says `open (firmware twin)`. The lamps' declaration runs through `plugins/verb_args.py`, which adds `--relay
firmware_twin` to `diagnose` AND `act`: `diagnose_args` reach only `diagnose`, and the driver's `act` would otherwise default to the
real relay server.

## Going real: one step each

**Lamps** (the route exists; HTTP from Linux): drop `"diagnose,act", "--relay", "firmware_twin", "--"` and the wrapper from
`command`, i.e. `command = ["uv", "run", "--quiet", "--project", "/home/bam/driver_iot_relay", "python", "-m",
"driver_iot_relay.diagnostics"]`. The driver's default is `http://192.168.1.66:8765`. Diagnose only reads (`GET /state`); switching
stays a person's act with `--confirm`. Do it after driver_iot_relay's parked real run.

**Cameras** (no route yet). The drivers already speak the plugin boundary over stdout, so the route is a transport for that
stdout, never a new protocol:

1. **ssh (recommended, smallest)**: `command = ["ssh", "win-b", "<the box's uv> run --quiet --project <driver checkout on the box>
   python -m driver_hikrobot.diagnostics"]`, `diagnose_args = ["--backend", "real"]`, `matches = ["host"]` (or a rig row with
   `kind = "check"` + `attach`). `win-b` is already in `~/.ssh/config` (192.168.1.66, key auth, BatchMode). The host appends
   `diagnose --device host --backend real`; ssh carries the args and the JSON lines back. Needs: the driver checked out and synced on
   the box (its vendor SDKs are there), and a `timeout_s` that covers ssh's connect. The rows then hang under this Computer with the
   box named in the description; a "Hyper box" rig row is the cleaner home once one exists.
2. **a small HTTP door on the box** (`GET /diagnose` returning the same lines), read by a stdlib plugin here. More moving parts;
   only worth it if ssh is refused on the box.
3. **a RobotDx host on the box** (the drivers' own `host:DESKTOP-E5OEN5S` match): the cameras land under the box's own Computer.
   Biggest step (a second host, and a way to see it from here).

## Known gaps (reported to the drivers, not patched here)

- driver_iot_relay 3aba2a2, `diagnostics.act` (identify branch): `LightPart.run("identify")` returns `values` as a mappingproxy and
  `_emit` cannot JSON it, so **Identify crashes** (exit 1). switch_on / switch_off work. Recorded as is in
  `tests/fixtures/plugins-three-parts`; `tests/test_three_parts.py` turns red when it is fixed.
- driver_iot_relay `diagnostics.diagnose`: the relay status reads "answers; the lamps are OFF" on the twin too; only the
  `hardware_id` (`firmware_twin`) says it is the twin. The cameras' `open` check names the backend.
- driver_hikrobot / driver_chnspec `diagnostics.diagnose`: the Settings tab's form shows field types, not values: the cameras' `config`
  lines use the SDK's names (`ExposureTime`, `exposure_us`), not the contract's settings fields. The values are on Configuration.
- driver_moteus 055e17c: `--conveyor 51` alone never shows the belt on a fresh adapter: diagnose scans CAN 1-32 (`SCAN_RANGE`) and
  queries a higher id only when the rack inventory or the expected setup names it on that adapter. `--expect-ids` is per run, so
  it would mark 51 missing on every adapter. Fix in the driver (an adapter-scoped `--conveyor 12038DC8:51` that also expects the
  board), or name board 51 on 12038DC8 in the expected setup.

## Tests

```bash
uv run --project /home/bam/io-diagnostics --group dev pytest /home/bam/io-diagnostics/tests/test_three_parts.py /home/bam/io-diagnostics/tests/test_conveyor_part.py -q
```

```bash
/usr/bin/node /home/bam/io-diagnostics/tests/test_three_parts_pages.js
```

```bash
/usr/bin/node /home/bam/io-diagnostics/tests/test_conveyor_part_pages.js
```

Re-record after a driver or declaration change (both run their drivers behind the device-free sandbox):

```bash
env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/io-diagnostics/tests/fixtures/plugins-three-parts/make_recording.py
```

## The OBSBOT through its LAN door (lane camera-routes, 2026-12-10)

Zach (2026-12-07): each robot is self-contained with its camera on itself; moving the camera is "just change the host in the system
description". The OBSBOT is on the arm mini PC (cell-3lf70284), whose `obsbot` service opens obsbot-net's LAN door at
`192.168.1.67:47911` (driver_obsbot's gateway: obsbot-net/1, newline JSON over TCP).

| piece | what |
|---|---|
| `plugins.d/obsbot_door.toml` | the declaration. WHERE the camera is = its `env`: `OBSBOT_NET_TCP` (obsbot-net's own variable) and `OBSBOT_DOOR_NAME`. Ships `enabled = false` until the real check below |
| `plugins/obsbot_door.py` | diagnose: connects, takes the gateway's CACHED state and health, leaves (read-only). Checks `door`, `health` (the node's own), `pan tilt zoom`, `moves` on a row `host/obsbot-<name>` under this Computer |
| `io_diagnostics/consoles/obsbot_door.py` | `DoorCamera`: the door dressed as the camera API the Command console drives (`move_to` / `move_by` / `center` / `read`); pictures only while the page looks (it subscribes, the box's image lease follows) |
| `obsbot_console.py --door` | the same "Aim the picture" console, its camera the door |

What the door cannot say is not invented: the gimbal's slew (the plot's "now" is what it was told, as for a USB camera), the step
sizes. A USB OBSBOT on this computer keeps its own row (`obsbot_ptz_camera.toml`) unchanged. The old `dora_obsbot.toml` check still
points at a node on this computer (`usb:3564:fef4@1-2`), which no longer runs since the camera moved: retire it when the door row is on.

**Proof tonight (hardware off; the box never contacted): a FAKE door**, `tests/fixtures/plugins-obsbot-door/fake_door.py`:
driver_obsbot's own `CameraGateway` and `CameraService` (the box's node), unchanged, with the dora hop replaced by a direct call, on
the firmware twin, on loopback. The box's pinned obsbot-net CLI (`~/.local/share/obsbot-net/pinned/current`) reads it as it reads
the box (status, goto, snapshot). `tests/test_camera_routes.py` runs the row and the Command tab through it, then stops the door and
sees `DoorUnreachable`.

```bash
env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --project /home/bam/io-diagnostics --group dev pytest /home/bam/io-diagnostics/tests/test_camera_routes.py -q
```

**The real check (parked for 2026-12-11, the box powered):** first read only, then one small move and back, from this workstation:

```bash
OBSBOT_NET_TCP=192.168.1.67:47911 OBSBOT_DOOR_NAME=cell-3lf70284 uv run --quiet --project /home/bam/driver_obsbot python /home/bam/io-diagnostics/plugins/obsbot_door.py diagnose --device ""
```

```bash
OBSBOT_NET_TCP=192.168.1.67:47911 uv run --quiet --project /home/bam/driver_obsbot --extra hardware python /home/bam/io-diagnostics/io_diagnostics/consoles/obsbot_console.py --backend real --door
```

(type `{"op": "line", "id": 1, "line": "status"}`, then `look left --degrees 5` and `look right --degrees 5` the same way.) Expect
`door` ok, `health` ok "streaming", the pose; then set `enabled = true` in `plugins.d/obsbot_door.toml` and open the row's Command tab.
