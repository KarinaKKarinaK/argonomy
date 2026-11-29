"""The CLI harness variants' rules, without a CLI, simulator or login."""

import asyncio
from pathlib import Path
from typing import Any, cast

from hebbian_rua import RobotToolCall

from rua_eval.agents.cli import ClaudeCodeAgent, CodexAgent
from rua_eval.agents.harness import (
    MIN_CALLS_LEFT,
    REFUSALS,
    ClaudeCodeHarnessAgent,
    CodexHarnessAgent,
    PersistentRobotTools,
)

NONE = cast(Any, None)


def robot_with(calls_left: int) -> PersistentRobotTools:
    robot = PersistentRobotTools(NONE, NONE, "follower", ["front"])
    robot.refusals_left, robot.total_calls = REFUSALS, 40
    robot.calls_left = lambda: calls_left
    return robot


def finish(success: bool) -> list[RobotToolCall]:
    return [RobotToolCall("1", "finish", {"success": success, "report": "r"})]


def test_early_give_up_is_refused_a_limited_number_of_times() -> None:
    robot = robot_with(30)
    for _ in range(REFUSALS):
        [result] = asyncio.run(robot.execute(finish(False)))
        assert (
            result.is_error
            and "Not accepted yet" in result.text
            and robot.finished is None
        )
    [result] = asyncio.run(robot.execute(finish(False)))
    assert not result.is_error and robot.finished is not None


def test_late_give_up_and_success_claims_are_accepted() -> None:
    late = robot_with(MIN_CALLS_LEFT - 1)
    [result] = asyncio.run(late.execute(finish(False)))
    assert not result.is_error and late.finished is not None
    early_success = robot_with(30)
    [result] = asyncio.run(early_success.execute(finish(True)))
    assert not result.is_error and early_success.finished is not None


def test_command_flags(tmp_path: Path) -> None:
    socket = tmp_path / "tools.sock"
    plain = CodexAgent(None).command(tmp_path, socket, "system", "task")
    harness = CodexHarnessAgent(None).command(tmp_path, socket, "system", "task")
    assert "--ephemeral" in plain and "--ephemeral" not in harness
    assert 'model_reasoning_effort="high"' in harness
    resume = CodexHarnessAgent(None).resume_command(
        tmp_path, socket, "system", "abc", "go on"
    )
    assert resume[-3:] == ["resume", "abc", "go on"]
    claude = ClaudeCodeAgent(None).command(tmp_path, socket, "system", "task")
    claude_harness = ClaudeCodeHarnessAgent(None).resume_command(
        tmp_path, socket, "system", "abc", "go on"
    )
    assert (
        "--no-session-persistence" in claude
        and "--no-session-persistence" not in claude_harness
    )
    assert claude_harness[:5] == ["claude", "-p", "go on", "--resume", "abc"]
    assert claude_harness[claude_harness.index("--effort") + 1] == "high"


def test_session_ids() -> None:
    codex = '{"type":"thread.started","thread_id":"t-1"}\n{"type":"turn.started"}'
    assert CodexAgent(None).session_id(codex) == "t-1"
    claude = 'not json\n{"type":"system","subtype":"init","session_id":"s-1"}'
    assert ClaudeCodeAgent(None).session_id(claude) == "s-1"
