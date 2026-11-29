#!/usr/bin/env python3
"""Write a two-arm RUA station profile from two SO-101s registered with RUA's setup tool.

    ./loops.sh profile2 <left USB serial> <right USB serial>
    python3 profiles/two_arms_profile.py LEFT RIGHT profiles/so101-two-arms.toml

RUA 0.1.11 selects one registered arm by itself (`rua serve` with no profile names it
`arm`); two arms need an explicit profile. This does what RUA's native setup does for one
arm (server-core/src/so101/discovery.rs), for `left` and `right`:

- ports: the serial devices named after each USB serial (macOS /dev/cu.usbmodem<serial>*,
  Linux /dev/serial/by-id/*<serial>*);
- calibration_ids so101_<serial>, copying each registry calibration.json into LeRobot's
  calibration directory if it is not there yet (RUA reads it from there);
- motor ids, joint signs and offsets, gripper sign, offset and endpoints from setup.toml.

Limits (RUA 0.1.11): signs, offsets and gripper endpoints are ONE set shared by both arms.
The left arm's are used; the script prints how far the right arm's differ. Base poses
come from so101-bimanual-layout (bases 381 mm apart, both facing +X): measure your mounts
and override [base_poses] before powered motion. Standard library only.
"""

import json
import os
import shutil
import sys
import tomllib
from glob import glob
from pathlib import Path


def registry() -> Path:
    if os.environ.get("SO101_SETUP_DIRECTORY"):
        return Path(os.environ["SO101_SETUP_DIRECTORY"])
    if os.environ.get("XDG_CONFIG_HOME"):
        return Path(os.environ["XDG_CONFIG_HOME"]) / "so101-setup"
    mac = Path.home() / "Library" / "Application Support" / "so101-setup"
    return mac if mac.is_dir() else Path.home() / ".config" / "so101-setup"


def lerobot_calibration() -> Path:
    root = os.environ.get("HF_LEROBOT_CALIBRATION") or str(
        Path.home() / ".cache" / "huggingface" / "lerobot" / "calibration"
    )
    return Path(root) / "robots" / "so_follower"


def port_for(serial: str) -> str:
    matches = sorted(glob(f"/dev/cu.usbmodem{serial}*") + glob(f"/dev/serial/by-id/*{serial}*"))
    if not matches:
        sys.exit(f"no serial device for {serial}: is that arm's USB adapter plugged in?")
    return matches[0]


def load(serial: str) -> dict:
    directory = registry() / "arms" / serial
    try:
        setup = tomllib.loads((directory / "setup.toml").read_text())
    except FileNotFoundError:
        sys.exit(f"{serial} is not registered in {registry()}: calibrate it with RUA's SO-101 setup first")
    calibration = lerobot_calibration() / f"so101_{serial}.json"
    if not calibration.exists():
        calibration.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(directory / "calibration.json", calibration)
        print(f"installed {calibration}")
    return setup


def toml_list(values: list) -> str:
    return "[" + ", ".join(repr(v) if not isinstance(v, float) else f"{v!r}" for v in values) + "]"


def main() -> None:
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    left_serial, right_serial, output = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    if left_serial == right_serial:
        sys.exit("the two serials must differ")
    left, right = load(left_serial), load(right_serial)
    if left["model_variant"] != right["model_variant"]:
        sys.exit(f"the arms are different assemblies ({left['model_variant']}, {right['model_variant']})")
    if left["motor_ids"] != right["motor_ids"]:
        sys.exit("the arms' motor ids differ; RUA shares one mapping between the arms")
    a, b = left["alignment"], right["alignment"]
    if a["joint_signs"] != b["joint_signs"] or a["gripper_sign"] != b["gripper_sign"]:
        sys.exit("the arms' joint signs differ; RUA shares one mapping between the arms")
    worst = max(
        abs(x - y)
        for x, y in zip(
            [*a["joint_offsets_radians"], a["gripper_offset_radians"]],
            [*b["joint_offsets_radians"], b["gripper_offset_radians"]],
            strict=True,
        )
    )
    ids = left["motor_ids"]
    order = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
    assembly = ', "so101-soft-gripper-camera-assembly"' if left["model_variant"] == "soft-gripper-camera" else ""
    text = f"""# Two registered SO-101s as `left` and `right`. Made by profiles/two_arms_profile.py
# from {left_serial} (left) and {right_serial} (right); re-run it after recalibrating.
# RUA 0.1.11 shares the alignment below between the arms: these are the LEFT arm's values.
# The right arm's offsets differ by up to {worst * 57.29578:.1f} degrees.
# BEFORE POWERED MOTION: measure the bases and set [base_poses.left] / [base_poses.right]
# (meters, shared world frame; the defaults put them 381 mm apart, both facing +X).
extends = ["so101"{assembly}, "so101-bimanual-layout"]
name = "so101-two-arms"

[guard]
heartbeat_timeout_seconds = 3.0  # as RUA's native setup for registered arms

[feetech]
ports = {{ left = "{port_for(left_serial)}", right = "{port_for(right_serial)}" }}
calibration_ids = {{ left = "so101_{left_serial}", right = "so101_{right_serial}" }}
motor_ids = {toml_list([ids[name] for name in order])}
gripper_motor_id = {ids["gripper"]}
joint_signs = {toml_list(a["joint_signs"])}
joint_offsets_radians = {toml_list(a["joint_offsets_radians"])}
gripper_sign = {a["gripper_sign"]}
gripper_offset_radians = {a["gripper_offset_radians"]!r}

[gripper]
closed_position_radians = {left["gripper"]["closed_position_radians"]!r}
open_position_radians = {left["gripper"]["open_position_radians"]!r}
"""
    output.write_text(text)
    print(f"wrote {output}")
    if worst > 0.035:
        print(
            f"WARNING: the right arm's offsets differ from the left's by up to {worst * 57.29578:.1f} "
            "degrees; RUA 0.1.11 uses one set, so the right arm will be off by that much. "
            "Check it at low speed, or recalibrate the arms to closer offsets."
        )
    print("Next: measure the bases, set [base_poses] in the file, then\n"
          f"  PROFILE={output} CAMERAS=\"left_wrist=...;right_wrist=...;front=...\" ./loops.sh station")


if __name__ == "__main__":
    main()
