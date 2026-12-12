"""One Foxglove layout per DEVICE TYPE, drawn from the channels a device deployment's data recorder advertises.

    camera (colour)   the picture (its own JPEG when the recorder sends foxglove.CompressedImage, else the raw frame),
                      the config in effect, and a Publish panel on `outside.set_config` when the recorder lets a
                      client write it (like_keras A86/A91): the bidirectional proof
    camera (RGBD)     the same with the colour and depth pictures side by side
    CAN bus           per board: one Plot (position in degrees, velocity, temperature) beside its Raw Messages; the
                      bus's own status and log on a second tab. No Publish panel: boards are read-only here, and the
                      recorder advertises no writable board input (A91 names only `set_config`)

The panels are robot_component_viz's (`robot_component_viz.foxglove`: panel, plot, raw, image, grid, the layout writer),
the same ones every component's standard view is drawn with, so this file only picks WHICH panels a device type shows.
WHY by channel, not by driver name: the recorder's advertise list is what the viewer can actually subscribe to, and
it is the contract that stays when the recorder moves into a dora node (coordinator, 2026-12-12).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RCV_SRC = Path("/home/bam/robot_component_viz/src")
if str(RCV_SRC) not in sys.path and RCV_SRC.is_dir():
    sys.path.insert(0, str(RCV_SRC))

from robot_component_viz.foxglove import _Writer, grid, image, markdown, panel, plot, raw, split, topic_path  # noqa: E402

IMAGE_SCHEMAS = ("foxglove.CompressedImage", "foxglove.RawImage")
BOARD = re.compile(r"\.(can\d+)\.current_state$")
# WHY these two writes: harmless and visible. A colour camera's exposure reads back in its config at once; an RGBD camera's
# stream switch (driver_realsense PEP 0005) turns its idle pictures on. Never a motor or board input.
# `_type` because like_keras decodes a client message as its codec JSON, which names the type (A86).
CAMERA_CONFIG = '{\n  "_type": "sensor/CameraConfig",\n  "exposure_time": 0.010\n}'
RGBD_CONFIG = '{\n  "_type": "sensor/CameraConfig",\n  "color_enabled": true,\n  "depth_enabled": true\n}'


def device_type(channels: dict[str, str]) -> str:
    """"rgbd", "camera", "bus" or "other" from {topic: schema name}."""
    if any(topic.endswith(".depth") for topic in channels):
        return "rgbd"
    if any(schema in IMAGE_SCHEMAS for schema in channels.values()):
        return "camera"
    if any(BOARD.search(topic) for topic in channels):
        return "bus"
    return "other"


def _one(channels: dict[str, str], suffix: str) -> str | None:
    return next((topic for topic in sorted(channels) if topic.endswith(suffix)), None)


def _picture(channels: dict[str, str], kind: str) -> str | None:
    """The colour picture to draw: the camera's own JPEG when it arrives as foxglove.CompressedImage (like_keras A90),
    else the decoded frame (foxglove.RawImage, ~6 MB a frame at 1080p). An RGBD camera's decoded frame always: the
    D405's driver has no `compressed()` and leaves that port silent."""
    if kind == "rgbd":
        return _one(channels, ".current_state")
    compressed = _one(channels, ".compressed")
    if compressed and channels[compressed] == "foxglove.CompressedImage":
        return compressed
    return _one(channels, ".current_state")


def publish(topic: str, datatype: str, value: str, title: str) -> dict:
    return panel("Publish", {"topicName": topic, "datatype": datatype, "buttonText": "Send to the camera",
                             "buttonTooltip": "", "buttonColor": "#2f6fdf", "advancedView": True, "value": value}, title)


def log_panel(topics: list[str], title: str) -> dict:
    return panel("RosOut", {"searchTerms": [], "minLogLevel": 1, "topicToRender": topics[0]} if topics else {}, title)


def camera_tree(channels: dict[str, str], kind: str) -> dict:
    pictures = [image(topic, title) for topic, title in (
        (_picture(channels, kind), "Colour"), (_one(channels, ".depth") if kind == "rgbd" else None, "Depth")) if topic]
    side = [raw(topic, "Config in effect") for topic in [_one(channels, ".current_config")] if topic]
    writable = _one(channels, "outside.set_config")
    if writable:
        title = "Set config (harmless: stream switch)" if kind == "rgbd" else "Set config (harmless: exposure)"
        side.append(publish(writable, channels[writable], RGBD_CONFIG if kind == "rgbd" else CAMERA_CONFIG, title))
        answer = _one(channels, ".response")
        if answer:  # the component's own answer to the write: the round trip, visible in the viewer
            reply = raw(answer, "The camera's answer to set_config")
            # WHY the filter: RobotDx's warm watch asks `identify` every second on the same port (PEP 0025)
            reply["config"]["topicPath"] += '{header.meta.set_config=="true"}'
            side.append(reply)
    live = split("row", [split("row", pictures), split("column", side)]) if side else split("row", pictures)
    dx = [raw(topic, title) for topic, title in ((_one(channels, ".diagnostics"), "Diagnostics"),
                                                  (_one(channels, ".metrics"), "Metrics")) if topic]
    logs = [topic for topic in channels if channels[topic] == "foxglove.Log"]
    tabs = [("Live", live)]
    if dx:
        tabs.append(("Dx", split("row", dx)))
    if logs:
        tabs.append(("Log", log_panel(logs, "Log")))
    return {"tabs": tabs, "active": 0}


def board_plot(topic: str, board: str) -> dict:
    """WHY `.data[0]`: like_keras's codec JSON writes an array as {dtype, shape, data}."""
    path = topic_path(topic)
    return plot(f"{board}: position (deg), velocity, temperature",
                [(f"{path}.position.data[0].@degrees", "position (deg)"), (f"{path}.velocity.data[0]", "velocity (rad/s)"),
                 (f"{path}.temperature.data[0]", "temperature (°C)")])


def bus_tree(channels: dict[str, str]) -> dict:
    boards = sorted(((BOARD.search(topic)[1], topic) for topic in channels if BOARD.search(topic)),
                    key=lambda pair: int(pair[0][3:]))
    cells = [split("row", [board_plot(topic, board), raw(topic, f"{board} state")]) for board, topic in boards]
    bus = [raw(topic, title) for topic, title in ((_one(channels, ".self.current_state"), "Bus status"),
                                                  (_one(channels, ".self.current_config"), "Bus config")) if topic]
    logs = [topic for topic in channels if channels[topic] == "foxglove.Log" and ".self." in topic]
    tabs = [("Boards", grid(cells, columns=2) if cells else markdown("No board answers on this bus.", "Boards"))]
    if bus:
        tabs.append(("Bus", split("row", bus + ([log_panel(logs, "Bus log")] if logs else []))))
    return {"tabs": tabs, "active": 0}


def layout(channels: dict[str, str], label: str = "") -> tuple[str, dict]:
    """(device type, Foxglove layout document) for a deployment's advertised {topic: schema name}."""
    kind = device_type(channels)
    if kind in ("camera", "rgbd"):
        tree = camera_tree(channels, kind)
    elif kind == "bus":
        tree = bus_tree(channels)
    else:
        tree = {"tabs": [("Topics", grid([raw(topic, topic) for topic in sorted(channels)][:6]))], "active": 0}
    writer = _Writer()
    root = writer.write(tree)
    if kind in ("camera", "rgbd"):  # WHY: the pictures are the point; the config and Publish column takes a third
        live = writer.config[root]["tabs"][0]["layout"]
        if isinstance(live, dict):
            live["splitPercentage"] = 68
    return kind, {"configById": writer.config, "globalVariables": {}, "userNodes": {}, "playbackConfig": {"speed": 1.0},
                  "layout": root}
