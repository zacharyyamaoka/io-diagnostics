"""The deployment buttons' seam (io_diagnostics/owner_control.py, ``/api/v1/deployments``): RobotDx calls the ``lk`` CLI as a
subprocess and passes its frozen contract through. A FAKE ``lk`` only (a tiny script set via IO_DIAGNOSTICS_LK_BIN
that logs its argv and prints the answer the test planned): no owner is started or stopped, no device is opened.

Checks: each route -> the CLI argv; exit codes 0 / 3 / 11 / 2 pass through as ``exit`` with the CLI's object; a refusal is a 200
with its ``why`` (never a 500); a missing binary, a timeout and a non-JSON last line are refusals too; the writes are page-only;
Detach pauses only RobotDx's like_keras reads of that device and Attach resumes them.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import textwrap
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from test_host_support import ROOT  # noqa: F401  (arms the hardware tripwire)

from io_diagnostics import owner_control
from io_diagnostics.host import make_host
from io_diagnostics.server import make_server, serve_in_thread

DEVICE_ROW = "host/usb1/port-1-3/usb-1-3"  # the F1 fixture's USB device at port 1-3


def owner(device, state, *, why=None, pid=None, address=None, name="usb:1209:2323:S1"):
    return {"device": device, "name": name, "state": state, "address": address, "pid": pid, "unit": None,
            "started_by": None, "why": why}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A fake lk: ``plan(verb, exit, last_line)`` sets its answer; ``calls()`` its argv, one list per run."""

    log, plans = tmp_path / "argv.jsonl", tmp_path / "plans.json"
    plans.write_text("{}")
    script = tmp_path / "lk"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import json, sys
        with open({str(log)!r}, "a") as out:
            out.write(json.dumps(sys.argv[1:]) + "\\n")
        plans = json.load(open({str(plans)!r}))
        verb = sys.argv[1] if len(sys.argv) > 1 else ""
        code, last = plans.get(verb, [2, None])
        print("human words first: " + verb)
        print(last if isinstance(last, str) else json.dumps(last))
        print("some stderr", file=sys.stderr)
        sys.exit(code)
        """))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv(owner_control.BIN_ENV, str(script))

    def plan(verb, code, last):
        found = json.loads(plans.read_text())
        found[verb] = [code, last]
        plans.write_text(json.dumps(found))

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    return types.SimpleNamespace(plan=plan, calls=calls, script=script)


# ------------------------------------------------------------------------------------------- the module


def test_status_start_stop_argv_and_exit_codes(fake):
    fake.plan("status", 0, [owner("usb:1209:2323:S1@1-3", "running", pid=42, address="unix:/run/user/1000/like_keras/x.sock")])
    found, code = owner_control.status()
    assert code == 0 and found[0]["state"] == "running" and found[0]["pid"] == 42
    fake.plan("status", 0, owner("usb:1209:2323:S1@1-3", "not-running"))
    found, code = owner_control.status("usb:1209:2323:S1@1-3")
    assert code == 0 and found["state"] == "not-running"
    fake.plan("start", 0, owner("k", "started", pid=7))
    assert owner_control.start("k") == (owner("k", "started", pid=7), 0)
    fake.plan("start", 3, owner("k", "already-running", pid=7, address="unix:/x.sock"))
    assert owner_control.start("k", timeout_s=4) == (owner("k", "already-running", pid=7, address="unix:/x.sock"), 3)
    fake.plan("start", 11, owner("k", "refused", why="driver exited 1: no such device"))
    assert owner_control.start("k")[1] == 11
    fake.plan("stop", 11, owner("k", "held-by-other", why="pid 99 (tview) holds it"))
    found, code = owner_control.stop("k")
    assert code == 11 and found["state"] == "held-by-other" and "tview" in found["why"]
    assert fake.calls() == [["status", "--json"], ["status", "usb:1209:2323:S1@1-3", "--json"], ["start", "k"],
                            ["start", "k", "--timeout", "4"], ["start", "k"], ["stop", "k"]]


def test_usage_error_and_garbage_become_refusals(fake):
    found, code = owner_control.stop("k")  # nothing planned: the fake exits 2 with "null" as its last line
    assert code == 2 and found["state"] == "refused" and found["device"] == "k" and found["why"]
    fake.plan("stop", 1, "Traceback: boom")
    found, code = owner_control.stop("k")
    assert code == 1 and found["state"] == "refused" and "some stderr" in found["why"]


def test_missing_binary_is_a_refusal_naming_the_env(monkeypatch, tmp_path):
    monkeypatch.setenv(owner_control.BIN_ENV, str(tmp_path / "nope"))
    found, code = owner_control.start("k")
    assert code == owner_control.EXIT_REFUSED and found["state"] == "refused" and owner_control.BIN_ENV in found["why"]


def test_default_binary_is_lk_in_robot_drivers_env(monkeypatch, tmp_path):
    monkeypatch.delenv(owner_control.BIN_ENV, raising=False)
    monkeypatch.delenv(owner_control.OLD_BIN_ENV, raising=False)
    assert owner_control.launcher_bin() == Path.home() / "robot_drivers" / ".venv" / "bin" / "lk"
    monkeypatch.setenv(owner_control.OLD_BIN_ENV, str(tmp_path / "old"))
    assert owner_control.launcher_bin() == tmp_path / "old"  # the first env name still works
    monkeypatch.setenv(owner_control.BIN_ENV, str(tmp_path / "lk"))
    assert owner_control.launcher_bin() == tmp_path / "lk"  # and IO_DIAGNOSTICS_LK_BIN wins


def test_the_old_routes_are_gone(server):
    with pytest.raises(urllib.error.HTTPError) as gone:
        get(server, "/api/v1/owners")
    assert gone.value.code == 404


def test_a_timeout_is_a_refusal(fake):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1.0)

    found, code = owner_control.start("k", run=slow)
    assert code == 11 and found["state"] == "refused" and "no answer" in found["why"]


# ------------------------------------------------------------------------------------------- the routes


@pytest.fixture(scope="module")
def server():
    host = make_host(fixture="F1", once=True)
    host.run_all_once()
    http = make_server(host, 0)
    serve_in_thread(http)
    yield host
    http.shutdown()
    http.server_close()


def get(host, path):
    with urllib.request.urlopen(host.url.rstrip("/") + path, timeout=10) as response:
        return response.status, json.loads(response.read())


def post(host, path, body, *, page=True):
    headers = {"Content-Type": "application/json"}
    if page:
        headers.update({"X-IO-Diagnostics": "ui", "Sec-Fetch-Site": "same-origin"})
    request = urllib.request.Request(host.url.rstrip("/") + path, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_get_owners_lists_and_resolves_a_row(server, fake):
    fake.plan("status", 0, [owner("usb:1209:2323:S1", "running", pid=5)])
    code, body = get(server, "/api/v1/deployments")
    assert code == 200 and body["exit"] == 0 and body["deployments"][0]["pid"] == 5
    fake.plan("status", 0, owner("whatever", "not-running"))
    code, body = get(server, f"/api/v1/deployments?path={DEVICE_ROW}")
    key = fake.calls()[-1][1]
    assert key.startswith("usb:") and key.endswith("@1-3"), key  # the row's USB key, as robot_drivers resolves it
    assert code == 200 and body["device"] == key and body["state"] == "not-running" and body["attached"] is True
    assert body["path"] == DEVICE_ROW and body["exit"] == 0
    code, body = get(server, "/api/v1/deployments?path=host")
    assert code == 200 and body["device"] is None and "no USB device" in body["why"]
    assert len(fake.calls()) == 2  # the host row asked no launcher


def test_start_and_stop_pass_the_cli_through(server, fake):
    fake.plan("start", 0, owner("dev", "started", pid=11))
    assert post(server, "/api/v1/deployments/start", {"device": "dev"}) == (200, {**owner("dev", "started", pid=11), "exit": 0})
    fake.plan("start", 3, owner("dev", "already-running", pid=11, address="unix:/s.sock"))
    code, body = post(server, "/api/v1/deployments/start", {"device": "dev"})
    assert code == 200 and body["exit"] == 3 and body["state"] == "already-running" and body["address"] == "unix:/s.sock"
    fake.plan("start", 11, owner("dev", "refused", why="owner exited: permission denied on /dev/ttyACM0"))
    code, body = post(server, "/api/v1/deployments/start", {"device": "dev"})
    assert code == 200 and body["exit"] == 11 and "permission denied" in body["why"]  # a refusal is never a 500
    fake.plan("stop", 11, owner("dev", "held-by-other", why="pid 4 (tview) is not a like_keras owner"))
    code, body = post(server, "/api/v1/deployments/stop", {"device": "dev"})
    assert code == 200 and body["exit"] == 11 and body["state"] == "held-by-other"
    fake.plan("stop", 0, owner("x", "stopped"))
    code, body = post(server, "/api/v1/deployments/stop", {"path": DEVICE_ROW})  # a row works too: the host names its key
    assert code == 200 and body["state"] == "stopped"
    assert fake.calls()[:4] == [["start", "dev"]] * 3 + [["stop", "dev"]]
    assert fake.calls()[4][0] == "stop" and fake.calls()[4][1].endswith("@1-3")


def test_writes_are_page_only_and_checked(server, fake):
    code, body = post(server, "/api/v1/deployments/start", {"device": "dev"}, page=False)
    assert code == 403 and body["refused"] == "NotFromPage"
    assert post(server, "/api/v1/deployments/start", {})[0] == 400
    assert post(server, "/api/v1/deployments/detach", {"device": "dev"})[0] == 400  # attach/detach are about a row
    assert post(server, "/api/v1/deployments/detach", {"path": "host"})[0] == 404
    assert fake.calls() == []


def test_detach_then_attach_a_row(server, fake):
    fake.plan("status", 0, owner("x", "running", pid=3))
    code, body = post(server, "/api/v1/deployments/detach", {"path": DEVICE_ROW})
    assert code == 200 and body["attached"] is False and body["device_id"] in server.detached
    assert get(server, f"/api/v1/deployments?path={DEVICE_ROW}")[1]["attached"] is False
    code, body = post(server, "/api/v1/deployments/attach", {"path": DEVICE_ROW})
    assert code == 200 and body["attached"] is True and not server.detached
    assert get(server, f"/api/v1/deployments?path={DEVICE_ROW}")[1]["attached"] is True
    assert all(call[0] == "status" for call in fake.calls())  # attach/detach never call the launcher: the owner is untouched


def test_detach_pauses_only_like_keras_reads_of_that_device(server):
    def job(via, device_id):
        return types.SimpleNamespace(spec=types.SimpleNamespace(via=via), device={"id": device_id})

    server.detached.add("usb:9-1")
    try:
        pause = server._detached_pause(job("like_keras", "usb:9-1"))
        assert pause is not None and pause.reason == "detached in RobotDx (Attach reads it again)"
        assert server._detached_pause(job("subprocess", "usb:9-1")) is None  # a driver's own subprocess is not an owner read
        assert server._detached_pause(job("like_keras", "usb:9-2")) is None
    finally:
        server.detached.clear()
