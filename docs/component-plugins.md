# Component plugins: RobotDx reaches a part only through its like_keras component

> Zach, 2026-12-11: "from now on robotdx should only communicate to component via like keras component".
> Decision: [PEP 0012](peps/0012-robotdx-reaches-a-part-only-through-its-like.md).

A part that has a like_keras component (`robot_drivers.component(driver)` -> robot_components' `ServoComponent`,
`CameraComponent`, ...) is read by RobotDx through that component's ports and nothing else:

| page source | component port | becomes |
|---|---|---|
| `state` | `current_state` (e.g. robot_msgs `ServoState`) | the `reading`'s `value`, drawn on the contract's page |
| `settings` | `current_config` (e.g. `ServoConfig`) | the `reading`'s `sources.settings` (the Settings form), and one read-only `config` record per field (dotted when nested) whose `applies` is the tier the component declares in `header.meta["apply"]` (docs/peps/0023) |
| — | `diagnostics` (robot_msgs `DiagnosticRecord`) | the part's `<title>: component` status (level, code, message, mode, uptime) |

## Declaring one

```toml
name = "moteus_servo"
kind = "component"
command = ["uv", "run", "--quiet", "--project", "/home/bam/robot_components", "--with", "moteus==1.0.0", "python"]
env = { PYTHONPATH = "/home/bam/driver_moteus/src" }
matches = ["host"]
period_s = 10

[component]
contract = "servo"                     # robot_drivers CONTRACTS key: its page is what RobotDx draws
groups = { can = "CAN bus (firmware twin)" }

[[component.parts]]
entity = "can/11"                      # the row, relative to the matched device
title = "CAN 11 · can11_hinge"
driver = "driver_moteus.part:MoteusServoPart"   # RobotDx builds it, wraps it, runs the component itself ...
args_list = ["can11_hinge"]
args = { can_id = 11, backend = "firmware_twin" }
# attach = "unix:/run/user/1000/like_keras/<system>.sock"   # ... or subscribes to a deployment already running it
```

`command` is only an interpreter that can import like_keras, robot_components, robot_drivers and the driver. The host appends
`plugins/component_subscriber.py --component <the table as JSON>`; to the runner it is an ordinary driver spec (`describe` /
`diagnose`), listed in `/api/v1/plugins` with `"via": "like_keras"`.

## What the subscriber does

1. `driver` parts: build the driver, put it in its type's component (`robot_drivers.component`), place it alone in a like_keras
   deployment that exposes `current_state`, `current_config` and `diagnostics` on its attach socket, start it.
   `attach` parts: use the given address.
2. Subscribe with `like_keras.ports.PortClient` (the client `lk echo` uses), wait for a value on each port (`wait_s`, default 5 s),
   then one more beat for fresh ones.
3. Print the entity, the status, and one `reading` on the contract's page. A silent health port (`current_state`, `diagnostics`, `depth`) makes the row's one
   `<row>: ports` status an error `NoPortValue` naming it; a silent `current_config` (published on change) is only said there, never an
   error (PEP 0028). Status names never depend on what arrived, so a port that speaks again clears its own error. A part whose type has no robot_components component is an error `NoComponent`: RobotDx opens no other
   way to it.

## A device whose driver knows what is under it: `owner` (PEP 0016)

A plugged adapter (an fdcanusb) is declared by its USB ids and its driver's **owner** builder, with no parts:

```toml
matches = ["usb:0483:5740", "usb:1209:2323"]
[component]
contract = "servo"
contracts = ["can_bus"]                            # every contract whose page a row may need
owner = "driver_moteus_owner:adapter_deployment"   # what the per-device owner runs; RobotDx never calls it
```

The subscriber only attaches to the device's owner socket (`$XDG_RUNTIME_DIR/like_keras/<device key>.sock`); with none, the
adapter reads "claimed, no owner". It draws the deployment's own description: `self` is the adapter itself (its page from its
contract), every other component a child row (`can11`, connected via the adapter), each label the part's own name. The Activity log
says `DriverMatched` when the device first gets its driver. Proof: `tests/test_component_plugin.py` with
`tests/fixtures/plugins-component/fake_owner.py`.

## The rule the host enforces

`io_diagnostics/plugins.py` keeps `COMPONENT_DRIVERS` (today `driver_moteus`). A `kind = "driver"` declaration whose command
runs one of those drivers (its old `diagnostics` subprocess) is refused at load, and the refusal names the fix. A driver not
listed (the cameras, the computer, the lamps) keeps its subprocess until its component is ready; list it then.

## Proof

- `tests/test_component_plugin.py`: the twin declaration `tests/fixtures/plugins-component/moteus_twin.toml` through a real `Host` on driver_moteus' firmware
  twin: the board row's status is the component's diagnostics, its node answers with the SERVO page and every State and Settings
  field fills; the retired subprocess is refused.
- robot_drivers `DriverRulers.test_d4_robotdx` runs this subscriber (`ROBOTDX_ROOT`, default `/home/bam/io-diagnostics`).
- Screenshot: `reports/media/component-servo-page-2026-12-11.png`.

## Open in Rerun / Open in Foxglove: the deployment's own recorder (PEP 0025)

Start the device's deployment with its data recorder (like_keras A87) and every row under the device links to THAT component's view
(robot_component_viz: Overview, State, Config, Logs, Dx), in Rerun's web viewer and in Foxglove:

    ~/robot_drivers/.venv/bin/lk start <device key> --record rerun,foxglove

The views come from `~/.config/like_keras/record.toml` (`rerun_views`, `foxglove_layouts`, `pythonpath`). RobotDx reads the
deployment's datasheet (`recorder`) over its attach socket (`io_diagnostics/component_viewers.py`); without a recorder the buttons
are disabled with that exact command. Proof: `tools/prove_component_viewers.sh <out dir>` (no hardware).

## Not yet

- No actions on a component part (an action is a write on its ports: `set_state`, `set_config`, `request`).
- The Command tab's console (PEP 0011) still runs its own twin process.
- Cameras: like_keras' LKF wire decodes a uint8 Image as float64, so a camera's component cannot be read over the socket yet.
