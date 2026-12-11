"""Lane E: a device's page drawn from its contract before any owner runs (source "registry")."""

from __future__ import annotations

import json

from io_diagnostics import device_page

CATALOG = {"contracts": {
    "can_bus": {"key": "can_bus", "part_type": "can_bus", "kind": "",
                "page": {"schema": "contract-page/0", "title": "CAN bus", "sections": []},
                "utilities": [{"name": "check_comms", "title": "Check communication", "summary": "scan it", "side_effect": "query"}]},
    "gripper": {"key": "gripper", "part_type": "gripper", "kind": "", "page": None, "utilities": []},
    "servo": {"key": "servo", "part_type": "servo", "kind": "", "page": {"schema": "contract-page/0", "title": "Servo", "sections": []},
              "utilities": []},
}}

MATCH = {"key": "usb:1209:2323", "manufacturer": "mjbots", "product": "fdcanusb", "contract": "can_bus",
         "children": ["servo", "conveyor"]}


def loaded(path="/x/contracts.json"):
    return {"state": "read", "path": path, "source": "robot_drivers_checkout",
            "contracts": json.loads(json.dumps(CATALOG["contracts"])), "error": None, "version": "0.1.0"}


def test_registry_page_before_any_owner():
    page = device_page.registry_page(MATCH, loaded(), owner_state="down")
    assert page == {"id": "can_bus", "page": CATALOG["contracts"]["can_bus"]["page"], "problem": "", "contract": "can_bus",
                    "value": None, "sources": {}, "stamp": None, "received": None, "age_s": None, "stale": False,
                    "source": "registry", "owner_state": "down", "children": ["servo", "conveyor"],
                    "catalog": "/x/contracts.json"}


def test_registry_page_without_a_page_says_so():
    page = device_page.registry_page({"key": "usb:1:2", "contract": "gripper"}, loaded(), owner_state="none")
    assert page["page"] is None and page["problem"] == "no page for contract 'gripper'"
    assert page["value"] is None and page["source"] == "registry" and page["children"] == []
    assert page["owner_state"] == "none"


def test_registry_page_contract_defaults_from_single_part_type_and_missing_catalog():
    missing = {"state": "missing", "path": None, "source": None, "contracts": {}, "error": None, "version": None}
    page = device_page.registry_page({"key": "usb:1:2", "part_types": ["servo"]}, missing, owner_state="down")
    assert page["contract"] == "servo" and page["page"] is None
    assert "catalog" in page["problem"] and page["catalog"] is None
    none = device_page.registry_page({"key": "usb:1:2"}, loaded(), owner_state="down")
    assert none["contract"] is None and none["page"] is None and none["problem"]
