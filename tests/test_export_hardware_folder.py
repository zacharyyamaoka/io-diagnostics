"""tools/export_description.py --hardware: a deployment's hardware folder pinned at one commit (lane fivebar-wire, 2026-12-10), and
the shipped moteus plugin naming that export, never a checkout or a .claude/worktrees/ path."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import export_description  # noqa: E402


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_a_hardware_folder_exports_at_one_commit_under_its_own_name(tmp_path, capsys):
    repo = tmp_path / "repo"
    folder = repo / "src/core/bam_robot_descriptions/hardware/arm"
    (folder / "j1").mkdir(parents=True)
    (folder / "hardware.py").write_text("HARDWARE = 1\n")
    (folder / "j1" / "hardware.py").write_text("HARDWARE = 2\n")
    (repo / "src/core/bam_robot_descriptions/hardware/other").mkdir()
    (repo / "src/core/bam_robot_descriptions/hardware/other/hardware.py").write_text("x = 0\n")
    git(repo.parent, "init", "-q", str(repo))
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
    sha = git(repo, "rev-parse", "--short", "HEAD")
    (folder / "hardware.py").write_text("HARDWARE = 'later'\n")  # the working tree moves on; the export does not

    argv = ["--hardware", "arm", "--sha", sha, "--repo", str(repo), "--destination", str(tmp_path / "out")]
    assert export_description.main(argv) == 0
    printed = Path(capsys.readouterr().out.strip())
    assert printed == tmp_path / "out" / f"arm@{sha}" / "arm" and printed.name == "arm"
    assert (printed / "hardware.py").read_text() == "HARDWARE = 1\n" and (printed / "j1" / "hardware.py").is_file()
    assert not (tmp_path / "out" / f"arm@{sha}" / "other").exists()
    stamp = json.loads((printed.parent / "EXPORTED.json").read_text())
    assert stamp["sha"] == git(repo, "rev-parse", "HEAD") and stamp["refresh"].endswith(f"--hardware arm --sha {sha}")
    assert not (printed / "EXPORTED.json").exists()  # beside the folder, never inside it (its lock hashes the folder)
    assert export_description.main(argv) == 0  # idempotent: the same commit is kept


def test_the_shipped_plugin_names_the_five_bars_pinned_export_and_scopes_the_pendulums_description():
    toml = (ROOT / "plugins.d" / "moteus_servo.toml").read_text()
    command = tomllib.loads(toml)["command"]
    folders = [command[i + 1] for i, word in enumerate(command) if word == "--hardware-folder"]
    pinned = [folder for folder in folders if "bam_fb_v2" in folder]
    assert len(pinned) == 1 and ".claude/worktrees" not in pinned[0]
    match = re.fullmatch(re.escape(str(export_description.HARDWARE_DESTINATION)) + r"/bam_fb_v2@([0-9a-f]{7,40})/bam_fb_v2", pinned[0])
    assert match, pinned[0]
    assert f"export_description.py --hardware bam_fb_v2 --sha {match.group(1)}" in toml  # one reproducible command, in the comment
    assert any(folder.endswith("/pendulum_can11") for folder in folders)
    assert "images" not in tomllib.loads(toml).get("console", {})  # the c1's image comes from driver_moteus now


def test_the_rack_reads_one_per_joint_parts_map_and_every_rack_folder_at_the_same_pinned_commit():
    """Lane rack-gaps (2026-12-11): driver_moteus 61c9ae7 takes a {joint: parts} map, so --description-for (which scoped the
    pendulum's flat list to pendulum_can11) is gone; the rack's two folders and the description are one bam_dev_pkgs commit
    (8259aa9da: sources["sign_provenance"] per station + one_dof_test_rack_parts.JOINT_PARTS), all pinned exports."""

    toml = (ROOT / "plugins.d" / "moteus_servo.toml").read_text()
    command = tomllib.loads(toml)["command"]
    assert "--description-for" not in command
    assert command[command.index("--description-parts") + 1] == "bam_robot_descriptions.one_dof_test_rack_parts:JOINT_PARTS"
    description = command[command.index("--description-path") + 1]
    match = re.fullmatch(re.escape(str(export_description.DESTINATION)) + r"/bam_robot_descriptions@([0-9a-f]{7,40})", description)
    assert match, description
    sha = match.group(1)
    folders = [command[i + 1] for i, word in enumerate(command) if word == "--hardware-folder"]
    for name in ("pendulum_can11", "one_dof_test_rack"):
        assert f"{export_description.HARDWARE_DESTINATION}/{name}@{sha}/{name}" in folders, (name, folders)
        assert f"export_description.py --hardware {name} --sha {sha}" in toml
    assert f"export_description.py --sha {sha}" in toml
    assert not [folder for folder in folders if ".claude/worktrees" in folder or folder.startswith("/home/bam/bam_ws/")]


def test_both_exports_read_bam_dev_pkgs_where_the_package_history_lives():
    """bam_ws is the thin workspace repo since 2026-12-10: the description's pins resolve only in bam_dev_pkgs."""

    assert export_description.REPO == Path("/home/bam/bam_ws/src/dev/bam_dev_pkgs")
