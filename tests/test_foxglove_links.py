"""Open in Foxglove: the `foxglove` field beside `rerun` on every node that can have one (docs/api-v1.md "The foxglove field").

Zach, 2026-12-11: within RobotDx every device ALWAYS has "Open in Rerun" and "Open in Foxglove". The always-on data recorder's
Foxglove backend (data_recorder sinks.FoxgloveSink) is one WebSocket server for the whole cell; the recorder's discovery doc
(the same rerun.json `rerun_links` reads) says where it is (`foxglove.url`), the link that opens it (`foxglove.open`) and its
topics (`foxglove.channels`). A device opens in Foxglove when the server carries a topic under the device's `entity_root`.

The oracle for the link is the recorder's own: data_recorder.sinks.open_in_foxglove (L881) for ws://127.0.0.1:8765 gives
OPEN_8765 below, byte for byte (written out here, not imported: RobotDx never imports the recorder). Nothing here touches hardware.
"""

from __future__ import annotations

import time

from test_host_support import make_host, standard_skeleton, usb_device
from test_rerun_links import BOARD, D435_KEY, NOW, by_path, doc, entry, recorder, shape_tree  # noqa: F401  (recorder: a fixture)

from io_diagnostics import rerun_links as rr

WS_8765 = "ws://127.0.0.1:8765"
OPEN_8765 = "https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=ws%3A%2F%2F127.0.0.1%3A8765"
BOARD_KEY = "moteus:272813EF/can:1"
CAMERA = "host/usb1/port-1-1/usb-1-1"
OBSBOT = "host/usb1/port-1-2/usb-1-2"
MOUSE = "host/usb1/port-1-4/usb-1-4"


def fox(*channels, url=WS_8765, open_link=OPEN_8765):
    """The doc's `foxglove` section as FoxgloveSink.status() writes it (live rerun.json, 2026-12-11)."""

    return {"url": url, "port": int(url.rsplit(":", 1)[1]), "requested_port": 8765, "open": open_link, "channels": list(channels)}


def attach(document):
    return by_path(rr.attach_tree(shape_tree(), {}, rr.Links(document, NOW)))


def test_the_link_is_the_recorders_own_format():
    assert rr.foxglove_link(WS_8765) == OPEN_8765
    assert rr.foxglove_link("ws://10.0.0.5:9000") == "https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=ws%3A%2F%2F10.0.0.5%3A9000"


def test_every_node_with_rerun_has_foxglove_and_no_other_node_does():
    found = attach(doc([entry(D435_KEY)], foxglove=fox(f"/{D435_KEY}/color")))
    with_rerun = {path for path, one in found.items() if "rerun" in one}
    with_foxglove = {path for path, one in found.items() if "foxglove" in one}
    assert with_rerun == with_foxglove and {"host", CAMERA, OBSBOT, BOARD} <= with_foxglove
    assert MOUSE not in with_foxglove


def test_a_listed_device_with_a_topic_under_its_root_opens_the_recorders_server():
    found = attach(doc([entry(D435_KEY), entry(BOARD_KEY, live=False)],
                       foxglove=fox(f"/{D435_KEY}/color", f"/{D435_KEY}/depth", f"/{BOARD_KEY}", "/events")))
    camera = found[CAMERA]["foxglove"]
    assert camera == {"url": OPEN_8765, "ws": WS_8765, "label": f"label of {D435_KEY}", "live": True,
                      "topics": [f"/{D435_KEY}/color", f"/{D435_KEY}/depth"]}
    board = found[BOARD]["foxglove"]
    assert board["url"] == OPEN_8765 and board["live"] is False and board["topics"] == [f"/{BOARD_KEY}"]


def test_a_root_is_matched_by_whole_path_segments():
    """/devices/can_1 is not a topic of /devices/can_11's device, nor the other way round."""

    found = attach(doc([entry(BOARD_KEY)], foxglove=fox(f"/{BOARD_KEY}0", f"/{BOARD_KEY}0/state")))
    assert found[BOARD]["foxglove"] == {"absent": rr.ABSENT_NO_TOPIC}


def test_a_listed_device_the_server_has_no_topic_for_says_so():
    found = attach(doc([entry(D435_KEY)], foxglove=fox("/devices/can_11", "/events")))
    assert found[CAMERA]["foxglove"] == {"absent": rr.ABSENT_NO_TOPIC}
    # Rerun still links it: the two answers are independent
    assert found[CAMERA]["rerun"]["url"].endswith(D435_KEY)


def test_an_unlisted_device_says_so_as_rerun_does():
    found = attach(doc([entry(D435_KEY)], foxglove=fox(f"/{D435_KEY}/color")))
    assert found[OBSBOT]["foxglove"] == {"absent": rr.ABSENT_NOT_LISTED}


def test_a_doc_without_a_foxglove_section_falls_back_to_the_recorders_default_port_and_says_it_assumed():
    found = attach(doc([entry(D435_KEY)]))
    camera = found[CAMERA]["foxglove"]
    assert camera["url"] == OPEN_8765 and camera["ws"] == WS_8765 and camera["assumed"] is True
    assert "topics" not in camera


def test_the_server_url_comes_from_the_doc_when_it_moved():
    """FoxgloveSink takes a free port when 8765 is held; the doc says which."""

    moved = "ws://127.0.0.1:8799"
    found = attach(doc([entry(D435_KEY)], foxglove=fox(f"/{D435_KEY}", url=moved, open_link=rr.foxglove_link(moved))))
    assert found[CAMERA]["foxglove"]["ws"] == moved and found[CAMERA]["foxglove"]["url"] == rr.foxglove_link(moved)


def test_the_host_and_a_rig_open_the_whole_cell():
    found = attach(doc([entry(D435_KEY, live=True)], foxglove=fox(f"/{D435_KEY}")))
    for path in ("host", "host/rig-1-dof-test-rack"):
        cell = found[path]["foxglove"]
        assert cell == {"url": OPEN_8765, "ws": WS_8765, "label": rr.FOXGLOVE_CELL_LABEL, "live": True}, path


def test_a_stale_or_missing_doc_says_no_recorder_is_running_with_its_start_command():
    stale = attach(doc([entry(D435_KEY)], updated=NOW - 60, start_cmd="data-recorder run", foxglove=fox(f"/{D435_KEY}")))
    assert stale[CAMERA]["foxglove"] == {"absent": rr.ABSENT_NO_RECORDER, "start_cmd": "data-recorder run"}
    none = attach(None)
    assert none[CAMERA]["foxglove"] == {"absent": rr.ABSENT_NO_RECORDER}


def test_attach_node_adds_both_fields():
    tree = shape_tree()
    nodes = by_path(tree)
    entity_of = lambda path: (nodes[path]["hardware_id"], nodes[path]["identity"]) if path in nodes else None
    camera = dict(nodes[CAMERA], children=[child["path"] for child in nodes[CAMERA]["children"]])
    out = rr.attach_node(camera, camera["children"], entity_of, {}, rr.Links(doc([entry(D435_KEY)], foxglove=fox(f"/{D435_KEY}/x")), NOW))
    assert out["rerun"]["url"].endswith(D435_KEY) and out["foxglove"]["topics"] == [f"/{D435_KEY}/x"]


def test_the_host_attaches_foxglove_to_state_and_node(tmp_path, recorder):  # noqa: F811
    d435 = usb_device("9-1", "8086", "0b07", "042222070792", label="Intel RealSense D435")
    d435["attrs"]["hardware_id"] = "usb:8086:0b07:037323022737"
    host = make_host(tmp_path, standard_skeleton(d435), [])
    host.refresh()
    recorder(doc([entry(D435_KEY)], updated=time.time(), foxglove=fox(f"/{D435_KEY}/color")))
    found = by_path(host.state()["tree"])
    camera = next(one for one in found.values() if one["hardware_id"] == "usb:8086:0b07:037323022737")
    assert camera["foxglove"]["url"] == OPEN_8765 and camera["foxglove"]["topics"] == [f"/{D435_KEY}/color"]
    assert host.node(camera["path"])["node"]["foxglove"] == camera["foxglove"]
    assert found["host"]["foxglove"]["label"] == rr.FOXGLOVE_CELL_LABEL
