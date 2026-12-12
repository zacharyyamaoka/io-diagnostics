"""A still of what the NATIVE Rerun viewer shows for a running view, with no window: Rerun's own headless viewer connects to the
view's gRPC (as `rerun --connect`, the button's native path, does), waits, and saves a screenshot through its control API.

    /home/bam/like_keras/.venv/bin/python /home/bam/bam_ws/src/core/io-monitor/docs/rerun_still.py rerun+http://127.0.0.1:41231/proxy out.png

For reports/open-in-rerun-2026-12-11.html only (docs/, never imported by RobotDx; it is a report tool, so it may import rerun).
The headless viewer is started and stopped by its own pid.
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("grpc_url")
    parser.add_argument("out")
    parser.add_argument("--wait-s", type=float, default=12.0)
    parser.add_argument("--size", default="1600x900")
    parser.add_argument("--frames", type=int, default=1, help="more than one: out is a pattern with {i} (a time-lapse for the hero)")
    parser.add_argument("--every-s", type=float, default=0.5)
    arguments = parser.parse_args()
    from rerun.experimental import ViewerClient

    port = free_port()
    rerun = Path(sys.executable).with_name("rerun")
    viewer = subprocess.Popen([str(rerun), "--headless", "--port", str(port), "--window-size", arguments.size, "--connect",
                               arguments.grpc_url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True)
    try:
        time.sleep(arguments.wait_s)
        client = ViewerClient(url=f"rerun+http://127.0.0.1:{port}/proxy")
        for index in range(arguments.frames):
            target = Path(arguments.out.format(i=index) if arguments.frames > 1 else arguments.out).resolve()
            client.save_screenshot(str(target))
            for _ in range(50):
                if target.is_file():
                    break
                time.sleep(0.1)
            time.sleep(arguments.every_s)
    finally:
        # WHY the group: the venv's `rerun` is a Python wrapper around the real binary; ending only the wrapper left the
        # headless viewer running (seen 2026-12-11)
        os.killpg(viewer.pid, signal.SIGTERM)
        viewer.wait(timeout=10)
    last = Path(arguments.out.format(i=arguments.frames - 1) if arguments.frames > 1 else arguments.out)
    print(last if last.is_file() else "no screenshot")
    return 0 if last.is_file() else 1


if __name__ == "__main__":
    raise SystemExit(main())
