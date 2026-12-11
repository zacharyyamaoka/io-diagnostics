"""Lane E: the merge rule for a device row's utilities (contract standard + driver live list + last-seen cache + owner-free
registry ones + plugin + host), and the state table for when the owner is up, down with a launcher, or down without one."""

from __future__ import annotations

from io_diagnostics import device_utilities

STANDARD = [{"name": "check_comms", "title": "Check communication", "summary": "read it once", "side_effect": "query"},
            {"name": "reset", "title": "Reset…", "summary": "restart it", "side_effect": "interrupts"},
            {"name": "identify", "title": "Identify (wiggle)", "summary": "wiggle it", "side_effect": "moves"}]
LIVE = [{"name": "check_comms", "title": "Check comms (moteus)", "summary": "query one board", "side_effect": "query"},
        {"name": "reset", "title": "Reset board", "summary": "", "side_effect": "interrupts"},
        {"name": "clear_faults", "title": "Clear faults", "summary": "stop + clear", "side_effect": "changes"}]
OWNERLESS = [{"name": "update_firmware", "title": "Update firmware", "summary": "flash it", "side_effect": "changes",
              "needs_owner": False, "exclusive": True, "contract": "servo", "module": "driver_moteus.ownerless"},
             {"name": "check_firmware", "title": "Check firmware", "summary": "read the version", "side_effect": "query",
              "needs_owner": False, "exclusive": False, "contract": "servo", "module": "driver_moteus.ownerless"},
             {"name": "set_id", "title": "Set CAN id", "summary": "", "side_effect": "changes",
              "needs_owner": False, "exclusive": True, "contract": "camera/rgb", "module": "x"}]
PLUGIN = [{"name": "reset", "title": "Plugin reset", "description": "the plugin's own", "danger": "interrupts", "scope": "node",
           "kind": "changes", "state": "ready", "reason": ""}]
HOST = [{"name": "reset_port", "title": "Reset USB port", "description": "replug", "danger": "interrupts", "scope": "device",
         "kind": "changes", "state": "ready", "reason": ""},
        {"name": "update_firmware", "title": "host flash", "description": "", "danger": "changes", "scope": "device",
         "kind": "changes", "state": "ready", "reason": ""},
        {"name": "start_owner", "title": "Start owner", "description": "start this device's owner process (robot-drivers launch)",
         "danger": "changes", "scope": "device", "kind": "changes"}]
HINT = "systemctl --user start lk-owner@usb:1209:2323:272813EF"


def merged(**overrides):
    args = dict(contract_key="servo", standard=STANDARD, live=None, cached=None, ownerless=OWNERLESS, plugin=[], host=HOST,
                owner_state="up", launcher_ok=True, owner_hint=HINT, device_name="usb:1209:2323:272813EF")
    args.update(overrides)
    return {item["name"]: item for item in device_utilities.merge(**args)}


def test_merge_dedupes_by_name_with_precedence():
    items = device_utilities.merge(contract_key="servo", standard=STANDARD, live=LIVE, cached=None, ownerless=OWNERLESS,
                                   plugin=PLUGIN, host=HOST, owner_state="up", launcher_ok=True, owner_hint=HINT)
    names = [item["name"] for item in items]
    assert len(names) == len(set(names)), names
    by = {item["name"]: item for item in items}
    assert by["reset"]["source"] == "plugin" and by["reset"]["title"] == "Plugin reset", "plugin beats the owner family"
    assert by["update_firmware"]["source"] == "ownerless", "owner-free beats host"
    assert by["check_comms"]["source"] == "live" and by["check_comms"]["title"] == "Check comms (moteus)", "live beats standard"
    assert by["clear_faults"]["source"] == "live"
    assert by["reset_port"]["source"] == "host"
    assert "set_id" not in by, "owner-free utilities for another contract are not offered here"
    # today's actions_json item plus three fields; side_effect -> danger is the identity
    for item in items:
        assert {"name", "title", "description", "danger", "scope", "kind", "confirm", "preconditions", "state", "reason",
                "executable", "owner", "second_confirm", "confirmations", "last_run", "source", "owner_state",
                "starts_owner"} <= set(item), item["name"]
    assert by["check_comms"]["danger"] == "query" and by["check_comms"]["description"] == "query one board"
    assert by["clear_faults"]["danger"] == "changes"
    # a field the live list leaves blank comes from the next known list (standard)
    assert by["check_comms"]["owner_state"] == "up" and by["check_comms"]["starts_owner"] is False

    cached = merged(cached=[{"name": "check_comms", "title": "Cached check", "summary": "", "side_effect": "query"}])
    assert cached["check_comms"]["source"] == "cached" and cached["check_comms"]["title"] == "Cached check"
    assert cached["check_comms"]["description"] == "read it once", "blank fields fall back to the standard's"
    both = merged(live=LIVE, cached=[{"name": "check_comms", "title": "Cached check", "summary": "", "side_effect": "query"}])
    assert both["check_comms"]["source"] == "live", "live beats cached"
    standard = merged()
    assert {standard[name]["source"] for name in ("check_comms", "reset", "identify")} == {"standard"}


def test_live_list_drops_standard_identify():
    live = merged(live=LIVE)
    assert "identify" not in live, "moteus real drops identify from its live list (part.py:879)"
    assert "check_comms" in live and "reset" in live
    cached = merged(cached=LIVE)
    assert "identify" not in cached, "the last-seen list filters the same way while the owner is down"
    assert "identify" in merged(), "with no live or cached list the standard set is offered whole"


def test_owner_down_is_ready_greyed_with_starts_owner():
    down = merged(owner_state="down", launcher_ok=True, cached=LIVE)
    for name in ("check_comms", "reset", "clear_faults"):
        item = down[name]
        assert item["state"] == "ready", "pressing still runs (the launcher starts the owner first)"
        assert item["owner_state"] == "down" and item["starts_owner"] is True
        assert item["source"] == "cached"
    assert down["start_owner"]["state"] == "ready" and down["start_owner"]["source"] == "host"
    assert down["update_firmware"]["state"] == "ready", "exclusive owner-free work runs while the owner is down"
    assert down["check_firmware"]["state"] == "ready"
    assert down["update_firmware"]["starts_owner"] is False


def test_owner_down_without_launcher_is_blocked_with_hint():
    down = merged(owner_state="down", launcher_ok=False)
    for name in ("check_comms", "reset", "identify"):
        item = down[name]
        assert item["state"] == "blocked"
        assert item["reason"] == "blocked: no owner answers and no launcher yet (robot_drivers PEP 0006)"
        assert item["fix"] == HINT
        assert item["starts_owner"] is False and item["owner_state"] == "down"
    assert down["start_owner"]["state"] == "blocked" and down["start_owner"]["fix"] == HINT
    assert down["update_firmware"]["state"] == "ready" and down["check_firmware"]["state"] == "ready"


def test_exclusive_blocked_while_owner_up():
    up = merged(owner_state="up", live=LIVE)
    assert up["update_firmware"]["state"] == "blocked"
    assert up["update_firmware"]["reason"] == (
        "blocked: needs the device without its owner (systemctl --user stop lk-owner@usb:1209:2323:272813EF)")
    assert up["check_firmware"]["state"] == "ready", "non-exclusive owner-free work runs beside the owner"
    assert up["start_owner"]["state"] == "nothing_to_do"
    assert up["check_comms"]["state"] == "ready" and up["check_comms"]["starts_owner"] is False
    assert up["reset_port"]["state"] == "ready", "host utilities keep their own evaluation"
