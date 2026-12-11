"""Export ONE commit of a Python package out of a git repo into a stable, pinned directory a plugin can import it from.

Used by plugins.d/moteus_servo.toml (docs/peps/0009): the moteus plugin reads the CAN 11 pendulum's parts list
(``bam_robot_descriptions.pendulum:PARTS``) from bam_ws at a pinned commit, never from a checkout's working files (the main
checkout's local main is stale; a ``.claude/worktrees/`` path is swept). Idempotent: an existing export of that commit is kept.

    python3 /home/bam/io-diagnostics/tools/export_description.py --sha 0dc597f7c

writes ``~/.local/share/io-diagnostics/descriptions/bam_robot_descriptions@0dc597f7c/bam_robot_descriptions/`` (+ EXPORTED.json).

``--hardware NAME`` exports a deployment's hardware folder (robot_msgs hwc/1) the same way, from bam_dev_pkgs (where
bam_robot_descriptions' code and history live since 2026-12-10), for the plugin's ``--hardware-folder``:

    python3 /home/bam/io-diagnostics/tools/export_description.py --hardware bam_fb_v2 --sha 20202ff94

writes ``~/.local/share/io-diagnostics/hardware/bam_fb_v2@20202ff94/bam_fb_v2/`` (the folder; its directory name stays the
folder's own, which ``--description-for`` and the folder's lock see) + EXPORTED.json beside it.
Stdlib only; reads the repo with ``git archive`` (no checkout, no network).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

REPO = Path("/home/bam/bam_ws")
PACKAGE_DIR = "src/core/bam_robot_descriptions/src/bam_robot_descriptions"
DESTINATION = Path.home() / ".local/share/io-diagnostics/descriptions"
STABLE_TOOL = "/home/bam/io-diagnostics/tools/export_description.py"
# WHY bam_dev_pkgs for a hardware folder (2026-12-10): bam_ws became the thin workspace repo; the package code and its history
# (the five-bar's bam_fb_v2 at 20202ff94) are in bam_dev_pkgs. The description pin (0dc597f7c) still resolves in bam_ws.
HARDWARE_REPO = Path("/home/bam/bam_ws/src/dev/bam_dev_pkgs")
HARDWARE_DIR = "src/core/bam_robot_descriptions/hardware"
HARDWARE_DESTINATION = Path.home() / ".local/share/io-diagnostics/hardware"


def export(repo: Path, sha: str, package_dir: str, destination: Path, refresh: str = "") -> Path:
    """``<destination>/<package>@<sha>``, the directory to put on sys.path. WHY a temporary directory renamed into place: a plugin
    run that starts mid-export sees either no export (one warning on the joint) or a whole one, never half a package."""

    package_dir = package_dir.strip("/")
    package = package_dir.rsplit("/", 1)[-1]
    full_sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"{sha}^{{commit}}"], check=True,
                              capture_output=True, text=True).stdout.strip()
    target = destination / f"{package}@{sha}"
    stamp = target / "EXPORTED.json"
    if stamp.exists() and json.loads(stamp.read_text()).get("sha") == full_sha:
        return target
    archive = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", full_sha, package_dir], check=True,
                             capture_output=True).stdout
    staging = destination / f".{package}@{sha}.tmp-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    prefix = package_dir.rsplit("/", 1)[0] + "/" if "/" in package_dir else ""
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        members = []
        for member in tar.getmembers():
            if not member.name.startswith(prefix + package):
                continue
            member.name = member.name[len(prefix):]
            members.append(member)
        tar.extractall(staging, members=members, filter="data")
    (staging / "EXPORTED.json").write_text(json.dumps({
        "repo": str(repo), "sha": full_sha, "package_dir": package_dir,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        # WHY the main checkout's path, not __file__: run from a worktree, __file__ is a path a sweep deletes
        "refresh": refresh or f"python3 {STABLE_TOOL} --sha {sha}",
    }, indent=1) + "\n")
    if target.exists():
        shutil.rmtree(target)
    staging.rename(target)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sha", required=True, help="the commit to export (the directory name keeps this spelling)")
    parser.add_argument("--repo", type=Path, default=REPO)
    parser.add_argument("--package-dir", default=PACKAGE_DIR, help="the package directory inside the repo")
    parser.add_argument("--destination", type=Path, default=DESTINATION)
    parser.add_argument("--hardware", metavar="NAME", help="export bam_robot_descriptions' hardware/NAME folder (from bam_dev_pkgs) "
                        "instead; prints the folder to pass as --hardware-folder")
    args = parser.parse_args(argv)
    if args.hardware:
        repo = HARDWARE_REPO if args.repo == REPO else args.repo
        destination = HARDWARE_DESTINATION if args.destination == DESTINATION else args.destination
        target = export(repo, args.sha, f"{HARDWARE_DIR}/{args.hardware}", destination,
                        refresh=f"python3 {STABLE_TOOL} --hardware {args.hardware} --sha {args.sha}")
        print(target / args.hardware)
        return 0
    print(export(args.repo, args.sha, args.package_dir, args.destination))
    return 0


if __name__ == "__main__":
    sys.exit(main())
