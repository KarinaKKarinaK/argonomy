"""The react loop plus two harness options from Embo-Harness (arXiv 2611.31201).

Embo-Harness tunes a frontier model's robot harness along four dimensions. Two
of them carry over to RUA without a synchronous simulator or a VLA:

- plan: before acting, one model call sees the first observation and writes
  ordered subgoals, each with an observable completion condition. The action
  turns then work through them in order: the model calls `complete_subgoal`
  when observations show the current one is achieved, and the tool result
  names the next. `finish` still ends the episode at any point.
- notes: manipulation reminders from failure cases, appended to the system
  prompt. Ours are for the SO-101 (`rua_eval/prompts/so101_notes.md`); pass
  another file to compare note sets.

Registered as `embo` (both), `embo_plan` and `embo_notes`; `react` is neither.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from google.genai import types
from hebbian_rua import RobotToolCall, RobotToolResult, RobotToolSpec
from hebbian_rua.client.llm.gemini import GeminiRobotTools
from hebbian_rua.client.llm.robot_tools import CallWrapper
from pydantic import BaseModel, ConfigDict, Field

from rua_eval.agents.base import AgentResult, EpisodeContext
from rua_eval.agents.react import (
    FinishingRobotTools,
    ReactAgent,
    count_usage,
    default_client,
)
from rua_eval.models import ModelError, parse_json

NOTES = Path(__file__).resolve().parent.parent / "prompts" / "so101_notes.md"
MAX_SUBGOALS = 8

PLAN_INSTRUCTIONS = (
    "You plan one episode for an SO-101 robot arm; another call will execute the plan "
    "with tools. From the task and the current observation, write the ordered subgoals "
    "that achieve the task. Each subgoal is one actionable step with a completion "
    "condition visible in the cameras or the robot state, for example 'Grasp the red "
    f"cube: it rises with the gripper'. Use at most {MAX_SUBGOALS}. Do not plan "
    'checks that need no action. Reply with JSON only: {"subgoals": ["...", "..."]}. '
    "Robot context: "
)
COMPLETE_DESCRIPTION = (
    "Mark the current subgoal achieved, once the latest observation shows its "
    "completion condition. evidence: what in the observation shows it. Call alone. "
    "The result names the next subgoal."
)


class PlanReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subgoals: list[str] = Field(min_length=1, max_length=MAX_SUBGOALS)


class CompleteArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence: str


class PlanningRobotTools(FinishingRobotTools):
    """FinishingRobotTools plus `complete_subgoal` while a plan is active."""

    subgoals: tuple[str, ...] = ()
    current: int = 0  # index into subgoals; len(subgoals) once all are complete
    log: Callable[..., None] | None = None

    def start_plan(self, subgoals: Sequence[str], log: Callable[..., None]) -> None:
        self.subgoals, self.current, self.log = tuple(subgoals), 0, log

    @property
    def tools(self) -> list[RobotToolSpec]:
        if not self.subgoals:
            return super().tools
        complete = RobotToolSpec(
            name="complete_subgoal",
            description=COMPLETE_DESCRIPTION,
            parameters_schema=CompleteArguments.model_json_schema(),
        )
        return [*super().tools, complete]

    async def execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None = None,
        *,
        expected_revision: int | None = None,
        expected_revisions: Mapping[str, int] | None = None,
    ) -> list[RobotToolResult]:
        if not any(call.name == "complete_subgoal" for call in calls):
            return await super().execute(
                calls,
                wrap,
                expected_revision=expected_revision,
                expected_revisions=expected_revisions,
            )
        try:
            if len(calls) != 1:
                raise ValueError(
                    "Call complete_subgoal alone; this batch was not executed."
                )
            if self.current >= len(self.subgoals):
                raise ValueError(
                    "Every subgoal is already complete. Check the task and call finish."
                )
            evidence = CompleteArguments.model_validate(calls[0].arguments).evidence
        except ValueError as error:
            return [
                RobotToolResult(c, str(error), is_error=True, data=str(error))
                for c in calls
            ]
        if self.log is not None:
            self.log(
                "subgoal_complete",
                index=self.current,
                subgoal=self.subgoals[self.current],
                evidence=evidence,
            )
        self.current += 1
        text = (
            f"Subgoal {self.current}/{len(self.subgoals)} complete. "
            + current_subgoal(self)
        )
        return [RobotToolResult(calls[0], text, is_error=False, data={"next": text})]


def current_subgoal(robot: PlanningRobotTools) -> str:
    if robot.current >= len(robot.subgoals):
        return "All subgoals are complete: confirm the task in the observation, then call finish."
    return f"Current subgoal {robot.current + 1}/{len(robot.subgoals)}: {robot.subgoals[robot.current]}"


class EmboAgent(ReactAgent):
    """react with Embo-Harness's explicit planning and notice reminders."""

    name = "embo"
    tools_class = PlanningRobotTools
    still_tools = frozenset({"observe", "complete_subgoal"})
    plan = True
    notes = True

    def __init__(
        self,
        model: str | None,
        client_factory: Callable[[], Any] = default_client,
        *,
        notes_file: Path = NOTES,
    ) -> None:
        super().__init__(model, client_factory)
        self.notes_file = notes_file
        if self.notes and not notes_file.is_file():
            raise ValueError(f"Notes file not found: {notes_file}")

    async def instructions(self, robot: Any) -> str:
        prompt = await super().instructions(robot)
        if self.notes:
            prompt += "\n\n" + self.notes_file.read_text()
        return prompt

    async def opening(
        self, context: EpisodeContext, robot: Any, client: Any, result: AgentResult
    ) -> list[types.Content]:
        task = [types.Part.from_text(text=context.instruction)]
        if not self.plan:
            return [types.Content(role="user", parts=task)]
        subgoals = await self._plan(context, robot, client, result)
        if not subgoals:
            return [types.Content(role="user", parts=task)]
        robot.start_plan(subgoals, context.log)
        listed = "\n".join(f"{i}. {goal}" for i, goal in enumerate(subgoals, start=1))
        guide = (
            f"\n\nPlan:\n{listed}\n\nWork through the subgoals in order. Call complete_subgoal "
            "alone when the latest observation shows the current one is achieved. If the plan "
            "stops fitting what you see, keep to the task: finish decides the episode. "
            + current_subgoal(robot)
        )
        return [
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=context.instruction + guide)],
            )
        ]

    async def _plan(
        self, context: EpisodeContext, robot: Any, client: Any, result: AgentResult
    ) -> list[str]:
        """One observe-only call that returns subgoals; [] if it gives none usable."""
        system = PLAN_INSTRUCTIONS + json.dumps(await robot.context())
        if self.notes:
            system += "\n\n" + self.notes_file.read_text()
        contents = [
            types.Content(
                role="user", parts=[types.Part.from_text(text=context.instruction)]
            ),
            (await GeminiRobotTools(robot).observe()).message,
        ]
        config = types.GenerateContentConfig(
            system_instruction=system, response_mime_type="application/json"
        )
        response = await client.models.generate_content(
            model=self.model, config=config, contents=contents
        )
        count_usage(result, response)
        try:
            subgoals = [
                goal.strip()
                for goal in parse_json(response.text or "", PlanReply).subgoals
            ]
        except ModelError as error:
            context.log(
                "plan_failed", error=str(error), text=(response.text or "")[:2000]
            )
            return []
        if not all(subgoals):
            context.log(
                "plan_failed", error="empty subgoal", text=(response.text or "")[:2000]
            )
            return []
        context.log("plan", subgoals=subgoals)
        return subgoals


class EmboPlanAgent(EmboAgent):
    name = "embo_plan"
    notes = False


class EmboNotesAgent(EmboAgent):
    name = "embo_notes"
    plan = False
