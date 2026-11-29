"""Two arms, wait_for_human and the human guard (rua_eval/shared_space.py), offline."""

import asyncio
import io
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
from hebbian_rua import RobotToolCall, RobotToolResult, RobotTools
from PIL import Image

from rua_eval.agents.base import Budget, EpisodeContext
from rua_eval.agents.react import FinishingRobotTools, ReactAgent
from rua_eval.runner import start_pose_for
from rua_eval.shared_space import (
    WAIT_TOOL,
    HumanGuard,
    PersonCheck,
    SharedSpaceTools,
)

NONE = cast(Any, None)


def jpeg(level: int) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.full((48, 64, 3), level, dtype=np.uint8)).save(buffer, "JPEG")
    return buffer.getvalue()


class FakeStation:
    """camera_jpeg returns the queued grey levels in turn, then the last one forever."""

    def __init__(self, levels: list[int]) -> None:
        self.levels = levels

    async def camera_jpeg(self, camera: str) -> SimpleNamespace:
        del camera
        level = self.levels.pop(0) if len(self.levels) > 1 else self.levels[0]
        return SimpleNamespace(jpeg=jpeg(level))


class FakeLease:
    def __init__(self) -> None:
        self.stopped: list[str] = []

    async def stop_arm(self, arm: str) -> None:
        self.stopped.append(arm)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


class Detector:
    def __init__(self, answers: list[bool]) -> None:
        self.answers = answers

    async def check(self, jpeg: bytes) -> PersonCheck:
        del jpeg
        near = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return PersonCheck(person_near_robot=near, why="hand on the table" if near else "nobody near")


def tools(station: object = NONE, cameras: tuple[str, ...] = ("front",), **space: Any) -> SharedSpaceTools:
    robot = SharedSpaceTools(cast(Any, station), NONE, "left", list(cameras))
    robot.lease = cast(Any, FakeLease())
    clock = FakeClock()
    robot.clock, robot.sleep = clock, clock.sleep
    return robot.share_space(**{"arms": ("left", "right"), **space})


def test_one_arm_and_no_person_is_plain_robot_tools() -> None:
    plain = RobotTools(NONE, NONE, "arm", [])
    robot = SharedSpaceTools(NONE, NONE, "arm", []).share_space(())
    assert [t.name for t in robot.tools] == [t.name for t in plain.tools]
    assert robot.shared_space_notes() == ""


def test_two_arms_name_each_arm_in_steps_and_previews() -> None:
    robot = tools()
    sequence = next(t for t in robot.tools if t.name == "action_sequence")
    step = sequence.parameters_schema["properties"]["steps"]["items"]
    assert set(step["properties"]["arms"]["properties"]) == {"left", "right"}
    preview = next(t for t in robot.tools if t.name == "preview_pose")
    assert preview.parameters_schema["required"][0] == "arm"
    assert preview.parameters_schema["properties"]["arm"]["enum"] == ["left", "right"]
    assert WAIT_TOOL not in [t.name for t in robot.tools]  # no person, no guard
    assert "2 SO-101 arms" in robot.shared_space_notes()


def test_previews_go_to_the_named_arm() -> None:
    robot = tools()
    seen: list[str] = []

    class ArmView:
        def __init__(self, arm: str) -> None:
            self.arm = arm

        async def execute(self, calls: list[RobotToolCall], wrap: object = None) -> list[RobotToolResult]:
            del wrap
            seen.append(self.arm)
            assert "arm" not in calls[0].arguments
            return [RobotToolResult(calls[0], "ok", is_error=False, data={})]

    robot.__dict__["_arm_views"] = {"left": ArmView("left"), "right": ArmView("right")}
    call = RobotToolCall("p", "preview_pose", {"arm": "right", "poses": []})
    [result] = asyncio.run(robot.execute([call]))
    assert seen == ["right"] and result.call is call and not result.is_error
    [missing] = asyncio.run(robot.execute([RobotToolCall("q", "preview_pose", {"poses": []})]))
    assert missing.is_error and "needs arm" in missing.text


def test_role_adds_rules_and_the_wait_tool() -> None:
    robot = tools(role="supervisor")
    assert WAIT_TOOL in [t.name for t in robot.tools]
    assert "gestures" in robot.shared_space_notes()
    with pytest.raises(ValueError):
        tools(role="boss")


def test_wait_returns_once_the_scene_changes_and_settles() -> None:
    # Still, then the person moves in (level 40 -> 120) and holds the gesture.
    station = FakeStation([40, 40, 40, 120, 120, 120, 120, 120, 120])
    robot = tools(station, role="supervisor")
    [result] = asyncio.run(robot.execute([RobotToolCall("w", WAIT_TOOL, {"max_seconds": 10})]))
    assert "changed after" in result.text and "settled" in result.text
    assert robot.clock() < 4  # returned early, not at max_seconds


def test_wait_times_out_on_a_still_scene() -> None:
    robot = tools(FakeStation([40]), role="collaborator")
    [result] = asyncio.run(robot.execute([RobotToolCall("w", WAIT_TOOL, {"max_seconds": 3})]))
    assert result.text == "no change in 3 s"


def test_wait_must_be_called_alone() -> None:
    robot = tools(FakeStation([40]), role="coworker")
    results = asyncio.run(
        robot.execute([RobotToolCall("w", WAIT_TOOL, {}), RobotToolCall("o", "observe", {})])
    )
    assert all(r.is_error and "alone" in r.text for r in results)


def test_wait_until_clear_asks_the_guard() -> None:
    guard = HumanGuard(Detector([True, True, False]), "front", period_seconds=0.5)
    robot = tools(FakeStation([40]), role="coworker", guard=guard)
    [result] = asyncio.run(robot.execute([RobotToolCall("w", WAIT_TOOL, {"until": "clear"})]))
    assert result.text.startswith("clear after 1.0 s")


def test_the_guard_stops_every_arm_when_a_person_comes_near(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow_move(self: RobotTools, calls: list[RobotToolCall], *arguments: object, **options: object) -> list[RobotToolResult]:
        del self, arguments, options
        await asyncio.sleep(0.5)  # until stopped, a real move keeps going
        return [RobotToolResult(c, '{"phase":{"state":"stopped"}}', is_error=True, data={}) for c in calls]

    monkeypatch.setattr(RobotTools, "execute", slow_move)
    guard = HumanGuard(Detector([False, True]), "front", period_seconds=0.01)
    robot = tools(FakeStation([40]), role="coworker", guard=guard)
    move = RobotToolCall("m", "action_sequence", {"steps": []})
    [result] = asyncio.run(robot.execute([move]))
    assert result.text.startswith("YIELDED") and "hand on the table" in result.text
    assert cast(FakeLease, robot.lease).stopped == ["left", "right"] and robot.yields == 1


def test_the_guard_leaves_moves_alone_when_nobody_is_near(monkeypatch: pytest.MonkeyPatch) -> None:
    async def move(self: RobotTools, calls: list[RobotToolCall], *arguments: object, **options: object) -> list[RobotToolResult]:
        del self, arguments, options
        await asyncio.sleep(0.05)
        return [RobotToolResult(c, "{}", is_error=False, data={}) for c in calls]

    monkeypatch.setattr(RobotTools, "execute", move)
    robot = tools(FakeStation([40]), guard=HumanGuard(Detector([False]), "front", period_seconds=0.01))
    [result] = asyncio.run(robot.execute([RobotToolCall("m", "action_sequence", {"steps": []})]))
    assert result.text == "{}" and cast(FakeLease, robot.lease).stopped == [] and robot.yields == 0


def test_react_prompt_and_tools_follow_the_episode() -> None:
    context = EpisodeContext(
        task="custom", instruction="Hand me the cup.", station=NONE, lease=NONE, arm="left",
        cameras=[], budget=Budget(), model="m", log=lambda *a, **k: None, sim=NONE, setup=NONE,
        arms=("left", "right"), human_role="collaborator",
    )  # fmt: skip
    agent = ReactAgent("m")
    robot = agent.tools_for(context)
    assert isinstance(robot, FinishingRobotTools) and robot.arms == ("left", "right")
    names = [t.name for t in robot.tools]
    assert {"action_sequence", "preview_pose", WAIT_TOOL, "finish"} <= set(names)
    prompt = asyncio.run(agent.instructions(robot))
    assert prompt.startswith("You operate 2 SO-101 robot arms") and "Take turns" in prompt


def test_the_right_arm_mirrors_the_start_pose() -> None:
    start = [1.4, -1.4, 0.7, 1.3, 0.0]
    assert start_pose_for("left", start) == start
    assert start_pose_for("right", start) == [-1.4, -1.4, 0.7, 1.3, 0.0]


def test_a_failing_guard_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    async def move(self: RobotTools, calls: list[RobotToolCall], *arguments: object, **options: object) -> list[RobotToolResult]:
        del self, arguments, options
        await asyncio.sleep(0.05)
        return [RobotToolResult(c, "{}", is_error=False, data={}) for c in calls]

    class Broken:
        async def check(self, jpeg: bytes) -> PersonCheck:
            raise RuntimeError("quota exceeded")

    monkeypatch.setattr(RobotTools, "execute", move)
    robot = tools(FakeStation([40]), guard=HumanGuard(Broken(), "front", period_seconds=0.01))
    [result] = asyncio.run(robot.execute([RobotToolCall("m", "action_sequence", {"steps": []})]))
    assert result.text.startswith("WARNING: the human guard could not check") and "quota exceeded" in result.text


def test_the_guard_watches_the_phone_exo_view_first(monkeypatch: pytest.MonkeyPatch) -> None:
    from rua_eval.shared_space import guard_from_environment

    monkeypatch.delenv("GUARD_CAMERA", raising=False)
    assert guard_from_environment(["left_wrist", "right_wrist", "phone_exo"], "m", True).camera == "phone_exo"
    assert guard_from_environment(["wrist", "front"], "m", True).camera == "front"
    assert guard_from_environment(["wrist"], "m", False) is None


def test_extra_cameras_join_results_that_carry_images(monkeypatch: pytest.MonkeyPatch) -> None:
    async def move(self: RobotTools, calls: list[RobotToolCall], *arguments: object, **options: object) -> list[RobotToolResult]:
        del self, arguments, options
        return [
            RobotToolResult(calls[0], "{}", is_error=False, data={}, cameras={"right_wrist": b"r"}),
            RobotToolResult(calls[1], "{}", is_error=False, data={}),
        ]

    class Fake:
        name = "left_wrist"

        def latest(self) -> bytes:
            return b"l"

    monkeypatch.setattr(RobotTools, "execute", move)
    robot = tools(external=[cast(Any, Fake())])
    calls = [RobotToolCall("o", "observe", {}), RobotToolCall("g", "get_state", {})]
    with_images, without = asyncio.run(robot.execute(calls))
    assert with_images.cameras == {"right_wrist": b"r", "left_wrist": b"l"} and without.cameras == {}
    assert "left_wrist" in robot.shared_space_notes()


def test_extra_cameras_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from rua_eval import external_cameras

    monkeypatch.setenv("EXTRA_CAMERAS", "left_wrist=USB Camera; front=/dev/video2")
    cameras = external_cameras.from_environment(skip=["front"])
    assert [(c.name, c.device) for c in cameras] == [("left_wrist", "USB Camera")]
    assert "avfoundation" in cameras[0].command() and "-atomic_writing" in cameras[0].command()
    assert external_cameras.from_environment(skip=["front"])[0] is cameras[0]  # one ffmpeg per process
    with pytest.raises(ValueError):
        external_cameras.parse("left_wrist")


def test_a_camera_refusal_is_retried_until_frames_return(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[int] = []

    async def move(self: RobotTools, calls: list[RobotToolCall], *arguments: object, **options: object) -> list[RobotToolResult]:
        del self, arguments, options
        attempts.append(len(calls))
        if len(attempts) < 3:
            text = "Tool call failed; its outcome may be unknown: HTTP 409: Required camera right_wrist is unavailable."
            return [RobotToolResult(c, text, is_error=True, data=text) for c in calls]
        return [RobotToolResult(c, "{}", is_error=False, data={}) for c in calls]

    monkeypatch.setattr(RobotTools, "execute", move)
    robot = tools()
    [result] = asyncio.run(robot.execute([RobotToolCall("m", "action_sequence", {"steps": []})]))
    assert not result.is_error and attempts == [1, 1, 1] and robot.clock() == 2.0


def test_the_model_is_nudged_after_calls_without_motion(monkeypatch: pytest.MonkeyPatch) -> None:
    async def answer(self: RobotTools, calls: list[RobotToolCall], *arguments: object, **options: object) -> list[RobotToolResult]:
        del self, arguments, options
        return [RobotToolResult(c, "{}", is_error=False, data={}) for c in calls]

    monkeypatch.setattr(RobotTools, "execute", answer)
    robot = tools()
    look = [RobotToolCall("o", "observe", {})]
    assert "NOTE" not in asyncio.run(robot.execute(look))[0].text
    assert "without moving" in asyncio.run(robot.execute(look))[0].text
    asyncio.run(robot.execute([RobotToolCall("m", "action_sequence", {"steps": []})]))
    assert "NOTE" not in asyncio.run(robot.execute(look))[0].text
