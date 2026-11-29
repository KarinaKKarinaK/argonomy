"""The embo loop's plan and notes options, with a fake model and a fake robot.

No simulation or API key: the robot's context and observations are canned, and
the scripted turns call only tools the agent handles itself (complete_subgoal,
finish). tests/test_react_loop.py covers the shared loop against the simulator.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from google.genai import types
from hebbian_rua import RobotToolCall

from rua_eval.agents.base import AgentResult, Budget, EpisodeContext
from rua_eval.agents.embo import (
    EmboAgent,
    EmboNotesAgent,
    EmboPlanAgent,
    PlanningRobotTools,
)
from tests.fakes import FakeGemini, images_in, model_text, model_turn

NONE = cast(Any, None)


class FakeRobot(PlanningRobotTools):
    observations = 0

    async def context(self) -> dict[str, object]:
        return {"profile": "fake-so101"}

    async def observe(self, note: str = "") -> Any:
        del note
        self.observations += 1
        return SimpleNamespace(text="arm at start pose", cameras={"front": b"jpeg"}, revisions={})


def fake_robot() -> FakeRobot:
    return FakeRobot(NONE, NONE, "follower", ["front"])


def run(
    agent_class: type[EmboAgent], responses: list, **options: Any
) -> tuple[AgentResult, FakeGemini, FakeRobot, list]:
    fake, robot, events = FakeGemini(responses), fake_robot(), []

    context = EpisodeContext(
        task="touch", instruction="Touch the red cube.", station=NONE, lease=NONE, arm="follower",
        cameras=["front"], budget=Budget(max_turns=6), model="fake",
        log=lambda event, **fields: events.append((event, fields)), sim=NONE, setup=NONE,
    )  # fmt: skip
    agent = agent_class("fake", client_factory=lambda: fake, **options)

    def tools_for(context: EpisodeContext) -> PlanningRobotTools:
        del context
        return robot  # in place of the station's tools

    agent.tools_for = tools_for
    result = asyncio.run(agent.run(context))
    return result, fake, robot, events


def first_part(content: types.Content) -> types.Part:
    assert content.parts
    return content.parts[0]


def tool_names(config: Any) -> list[str]:
    return [
        d.name for tool in config.tools or [] for d in tool.function_declarations or []
    ]


PLAN = json.dumps(
    {
        "subgoals": [
            "Move above the red cube: it is centered below the jaws",
            "Lower to touch it",
        ]
    }
)


def test_plan_subgoals_and_notes() -> None:
    result, fake, robot, events = run(
        EmboAgent,
        [
            model_text(PLAN),
            model_turn("complete_subgoal", {"evidence": "cube under the jaws"}),
            model_turn("complete_subgoal", {"evidence": "jaw tip on the cube"}),
            model_turn("finish", {"success": True, "report": "touched"}),
        ],
    )
    assert (result.turns, result.tool_calls, result.claimed_success) == (4, 3, True)
    assert result.input_tokens == 400  # the planning call counts too
    plan_config, action_config = fake.configs[0], fake.configs[-1]
    assert (
        not plan_config.tools and images_in(fake.requests[0]) == 1
    )  # planned from an observation
    assert "SO-101 manipulation notes" in str(plan_config.system_instruction)
    assert "SO-101 manipulation notes" in str(action_config.system_instruction)
    assert "complete_subgoal" in tool_names(action_config)
    task_message = first_part(fake.requests[1][0]).text or ""
    assert (
        "1. Move above the red cube" in task_message
        and "Current subgoal 1/2" in task_message
    )
    # complete_subgoal moves nothing, so no fresh observation follows it.
    assert robot.observations == 2  # one for planning, one before the first action turn
    # A subgoal is logged while its tool call runs, before the turn that made it.
    assert [name for name, _ in events] == [
        "plan",
        "subgoal_complete",
        "turn",
        "subgoal_complete",
        "turn",
        "turn",
    ]
    last_result = first_part(fake.requests[-1][-1]).function_response
    assert "All subgoals are complete" in str(last_result)


def test_unusable_plan_falls_back_to_the_plain_task() -> None:
    result, fake, _, events = run(
        EmboAgent,
        [
            model_text("I would start by looking."),
            model_turn("finish", {"success": False, "report": "no"}),
        ],
    )
    assert result.turns == 2 and result.claimed_success is False
    assert events[0][0] == "plan_failed"
    assert "complete_subgoal" not in tool_names(fake.configs[-1])
    assert first_part(fake.requests[1][0]).text == "Touch the red cube."


def test_notes_only_makes_no_planning_call() -> None:
    result, fake, _, _ = run(
        EmboNotesAgent, [model_turn("finish", {"success": False, "report": "no"})]
    )
    assert result.turns == 1 and len(fake.configs) == 1
    assert "SO-101 manipulation notes" in str(fake.configs[0].system_instruction)
    assert "complete_subgoal" not in tool_names(fake.configs[0])


def test_plan_only_leaves_the_notes_out() -> None:
    _, fake, _, _ = run(
        EmboPlanAgent,
        [model_text(PLAN), model_turn("finish", {"success": False, "report": "no"})],
    )
    assert all(
        "manipulation notes" not in str(c.system_instruction) for c in fake.configs
    )
    assert "complete_subgoal" in tool_names(fake.configs[-1])


def test_another_notes_file(tmp_path: Path) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text("## Lessons\n- Grip the red cube by its sides.")
    _, fake, _, _ = run(
        EmboNotesAgent,
        [model_turn("finish", {"success": False, "report": "no"})],
        notes_file=notes,
    )
    assert "Grip the red cube by its sides." in str(fake.configs[0].system_instruction)


def test_complete_subgoal_rules() -> None:
    robot = fake_robot()
    robot.start_plan(["only step"], lambda *_, **__: None)
    call = RobotToolCall("1", "complete_subgoal", {"evidence": "done"})
    finish = RobotToolCall("2", "finish", {"success": True, "report": "x"})
    [mixed, _] = asyncio.run(robot.execute([call, finish]))
    assert mixed.is_error and robot.current == 0 and robot.finished is None
    [done] = asyncio.run(robot.execute([call]))
    assert not done.is_error and robot.current == 1
    [again] = asyncio.run(robot.execute([call]))
    assert again.is_error and "already complete" in again.text
