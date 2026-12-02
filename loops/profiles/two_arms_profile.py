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

Limits (RUA 0.1.11): signs, offsets and gripper endpoints are ONE set shared by both arms
(hebbian_so101 FeetechSettings). This writes the MEAN of the two arms' offsets, and gripper
endpoints moved onto that mean offset, and prints each arm's remaining error per joint. With
stop-to-stop sweeps from the rest pose, the arms agree within a few degrees (an offset is
`reference angle - reference position from the middle of the swept range`, so a short sweep
or an off-pose reference shifts it). Base poses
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
    left_offsets = [*a["joint_offsets_radians"], a["gripper_offset_radians"]]
    right_offsets = [*b["joint_offsets_radians"], b["gripper_offset_radians"]]
    shared = [(x + y) / 2 for x, y in zip(left_offsets, right_offsets, strict=True)]
    worst = max(abs(x - y) / 2 for x, y in zip(left_offsets, right_offsets, strict=True))
    # Gripper endpoints are joint angles computed with each arm's own gripper offset: move
    # them onto the shared offset, then average.
    def endpoint(setup: dict, alignment: dict, key: str) -> float:
        return setup["gripper"][key] + shared[5] - alignment["gripper_offset_radians"]
    closed = (endpoint(left, a, "closed_position_radians") + endpoint(right, b, "closed_position_radians")) / 2
    opened = (endpoint(left, a, "open_position_radians") + endpoint(right, b, "open_position_radians")) / 2
    joints = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
    print(f"{'joint':14s} {'left':>7s} {'right':>7s} {'shared':>7s}  each arm off by")
    for name, x, y, m in zip(joints, left_offsets, right_offsets, shared, strict=True):
        print(f"{name:14s} {x:+7.3f} {y:+7.3f} {m:+7.3f}  {abs(x - y) / 2 * 57.29578:4.1f} deg")
    ids = left["motor_ids"]
    order = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]
    assembly = ', "so101-soft-gripper-camera-assembly"' if left["model_variant"] == "soft-gripper-camera" else ""
    text = f"""# Two registered SO-101s as `left` and `right`. Made by profiles/two_arms_profile.py
# from {left_serial} (left) and {right_serial} (right); re-run it after recalibrating.
# RUA 0.1.11 shares the alignment below between the arms: the MEAN of both arms' values,
# so each arm is off by at most {worst * 57.29578:.1f} degrees on some joint.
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
joint_offsets_radians = {toml_list(shared[:5])}
gripper_sign = {a["gripper_sign"]}
gripper_offset_radians = {shared[5]!r}

[gripper]
closed_position_radians = {closed!r}
open_position_radians = {opened!r}
"""
    output.write_text(text)
    print(f"wrote {output}")
    if worst > 0.05:
        print(
            f"WARNING: with one shared set, an arm is off by up to {worst * 57.29578:.1f} degrees. "
            "Redo that joint on both arms: reference exactly as the rest pose, sweep stop to stop."
        )
    print("Next: measure the bases, set [base_poses] in the file, then\n"
          f"  PROFILE={output} CAMERAS=\"left_wrist=...;right_wrist=...;front=...\" ./loops.sh station")


if __name__ == "__main__":
    main()
