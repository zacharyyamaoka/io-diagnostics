# Component plugins: RobotDx reaches a part only through its like_keras component

> Zach, 2026-12-11: "from now on robotdx should only communicate to component via like keras component".
> Decision: [PEP 0012](peps/0012-robotdx-reaches-a-part-only-through-its-like.md).

A part that has a like_keras component (`robot_drivers.component(driver)` -> robot_components' `ServoComponent`,
`CameraComponent`, ...) is read by RobotDx through that component's ports and nothing else:

| page source | component port | becomes |
|---|---|---|
| `state` | `current_state` (e.g. robot_msgs `ServoState`) | the `reading`'s `value`, drawn on the contract's page |
| `settings` | `current_config` (e.g. `ServoSettings`) | the `reading`'s `sources.settings` (the Settings form) |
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
3. Print the entity, the status, and one `reading` on the contract's page. A port that stays silent is an error status
   `NoPortValue` naming it. A part whose type has no robot_components component is an error `NoComponent`: RobotDx opens no other
   way to it.

## The rule the host enforces

`io_diagnostics/plugins.py` keeps `COMPONENT_DRIVERS` (today `driver_moteus`). A `kind = "driver"` declaration whose command
runs one of those drivers (its old `diagnostics` subprocess) is refused at load, and the refusal names the fix. A driver not
listed (the cameras, the computer, the lamps) keeps its subprocess until its component is ready; list it then.

## Proof

- `tests/test_component_plugin.py`: the shipped `plugins.d/moteus_servo.toml` through a real `Host` on driver_moteus' firmware
  twin: the board row's status is the component's diagnostics, its node answers with the SERVO page and every State and Settings
  field fills; the retired subprocess is refused.
- robot_drivers `DriverRulers.test_d4_robotdx` runs this subscriber (`ROBOTDX_ROOT`, default `/home/bam/io-diagnostics`).
- Screenshot: `reports/media/component-servo-page-2026-12-11.png`.

## Not yet

- No actions on a component part (an action is a write on its ports: `set_state`, `set_config`, `request`).
- The Command tab's console (PEP 0011) still runs its own twin process.
- Cameras: like_keras' LKF wire decodes a uint8 Image as float64, so a camera's component cannot be read over the socket yet.
