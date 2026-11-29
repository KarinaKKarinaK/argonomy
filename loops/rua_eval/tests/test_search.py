"""Offline checks of the search agent's pure parts: no simulation, no model."""

import json
import math

import pytest

from rua_eval.agents.search import (
    Attempt,
    Candidate,
    CandidatesReply,
    geometry_problem,
    is_repeat,
    sequence_problem,
)
from rua_eval.models import ModelError, parse_json
from rua_eval.perception import Basket, SeenObject, project, yaw_degrees

NUT = SeenObject("o1", "black_nut_0", (0.20, 0.03, 0.0065), 10.0)


def proven_grasp(nut: SeenObject, behind_mm: float = 19.0, z_mm: float = 12.0) -> Candidate:
    """The grasp the scripted baseline passes 20/20 with: fixed jaw on the base side, jaw yaw = heading + 180."""
    x, y = (1000 * v for v in nut.position[:2])
    heading = math.atan2(y, x)
    return Candidate(
        tool_point_mm=[x - behind_mm * math.cos(heading), y - behind_mm * math.sin(heading), z_mm],
        jaw_yaw_degrees=math.degrees(heading) + 180,
    )


def test_the_proven_grasp_passes_the_geometry_check() -> None:
    assert geometry_problem(proven_grasp(NUT), NUT, []) is None


def test_a_fixed_jaw_too_close_fails() -> None:
    # 12 mm: the fixed jaw lands on the nut's corners (they reach 14 mm); the first eval tripped on these
    assert "along the moving-jaw side" in (geometry_problem(proven_grasp(NUT, behind_mm=12), NUT, []) or "")


def test_jaws_on_the_wrong_side_fail() -> None:
    flipped = proven_grasp(NUT).model_copy(update={"jaw_yaw_degrees": proven_grasp(NUT).jaw_yaw_degrees + 180})
    assert "along the moving-jaw side" in (geometry_problem(flipped, NUT, []) or "")


def test_grasp_height_limits() -> None:
    assert "outside" in (geometry_problem(proven_grasp(NUT, z_mm=5), NUT, []) or "")
    assert "outside" in (geometry_problem(proven_grasp(NUT, z_mm=20), NUT, []) or "")


def test_a_neighbor_in_the_jaw_span_fails() -> None:
    beyond = SeenObject("o2", "steel_nut_0", (0.225, 0.034, 0.0065), 0.0)  # just past the nut, in the open jaw's path
    assert "o2" in (geometry_problem(proven_grasp(NUT), NUT, [beyond]) or "")


def test_repeats_of_failed_attempts_are_caught() -> None:
    candidate = proven_grasp(NUT)
    failed = Attempt(1, candidate.model_dump(), "missed", "")
    nudged = candidate.model_copy(update={"tool_point_mm": [candidate.tool_point_mm[0] + 1, *candidate.tool_point_mm[1:]]})
    assert is_repeat(nudged, [failed]) == 1
    moved = candidate.model_copy(update={"tool_point_mm": [candidate.tool_point_mm[0] + 6, *candidate.tool_point_mm[1:]]})
    assert is_repeat(moved, [failed]) is None
    assert is_repeat(candidate, [Attempt(1, candidate.model_dump(), "in_basket", "")]) is None


def test_sequence_problem_reports_the_first_unfinished_step() -> None:
    done = {"phase": {"state": "completed"}, "steps": []}
    assert sequence_problem(json.dumps(done)) is None
    tripped = {
        "phase": {"state": "stopped"},
        "steps": [[{"record": {"label": "move_to_pose", "completion": {"outcome": "tripped", "detail": "Effort limit"}}}]],
    }
    assert sequence_problem(json.dumps(tripped)) == "move_to_pose: tripped: Effort limit"
    limited = {
        "phase": {"state": "stopped"},
        "steps": [[{"record": {"label": "move_to_pose", "completion": {"outcome": "completed"}, "pose_limited": {"advice": "Try X"}}}]],
    }
    assert sequence_problem(json.dumps(limited)) == "move_to_pose: pose limited: Try X"


def test_parse_json_takes_bare_or_fenced_objects() -> None:
    body = '{"candidates": [{"tool_point_mm": [1, 2, 12], "jaw_yaw_degrees": 90}]}'
    assert parse_json(f"Here you go:\n```json\n{body}\n```", CandidatesReply).candidates[0].jaw_yaw_degrees == 90
    assert parse_json(f"text {body} more", CandidatesReply).candidates[0].gripper_opening == 0.5
    with pytest.raises(ModelError):
        parse_json("no json here", CandidatesReply)
    with pytest.raises(ModelError):
        parse_json('{"candidates": []}', CandidatesReply)


def test_projection_and_yaw() -> None:
    u, v = project("top", (0.20, 0.0, 0.0)) or (0, 0)
    assert abs(u - 320) < 0.5 and abs(v - 240) < 0.5  # the top camera looks straight at (0.2, 0, 0)
    u_left, _ = project("top", (0.20, 0.05, 0.0)) or (0, 0)
    assert u_left < u  # +Y is image left in the top view
    assert project("front", (1.0, 0.0, 0.0)) is None  # behind the front camera
    assert abs(yaw_degrees([math.cos(math.radians(15)), 0, 0, math.sin(math.radians(15))]) - 30) < 1e-9


def test_basket_contains() -> None:
    basket = Basket((0.12, 0.20), (0.055, 0.045), 0.045)
    assert basket.contains((0.13, 0.21, 0.012))
    assert not basket.contains((0.18, 0.21, 0.012))  # past the inner wall
    assert not basket.contains((0.13, 0.21, 0.08))  # above the rim: still in the jaws
