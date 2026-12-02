"""Baseline: RUA's quickstart loop with Gemini (observe → model → tools → repeat).

Copy this file to try another architecture or loop. The pieces worth varying are
`instructions` (the system prompt), `tools_for` (which RUA capabilities the model
gets) and `run` (the loop itself).
"""

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict

from hebbian_rua import (
    RobotToolCall,
    RobotToolResult,
    RobotTools,
    RobotToolSpec,
    filter_sequence_actions,
)
from hebbian_rua.client.llm.gemini import GeminiRobotTools
from hebbian_rua.client.llm.robot_tools import CallWrapper

from rua_eval.agents.base import AgentResult, EpisodeContext
from rua_eval.shared_space import SharedSpaceTools, guard_from_environment

INSTRUCTIONS = (
    "You operate one SO-101 robot arm through tools. In the base frame, +X is forward "
    "from the arm, +Y is left and +Z is up; camera image directions depend on camera "
    "pose. The tool point is the fixed jaw's tip. Choose the next useful action; use "
    "preview_pose for a specific feasibility question. Fresh observations follow "
    "action batches automatically. After a limited or incomplete action, read its "
    "summary before replanning: pose_limited.advice gives the shortfall and an "
    "alternative to try; a stopped_short move's completion detail says how far short "
    "it stopped (usually against the table or an object). Do not repeat a failed "
    "target unchanged. When the task is done, or you are sure it cannot be done, call "
    "finish alone with an honest success flag. Robot context: "
)


NUDGE = (
    "You replied without calling a tool, and the task is not finished: {left} model calls "
    "remain. Keep working: observe if unsure, try a different approach if the last one failed, "
    "and call finish alone when the task is done or truly cannot be done."
)


class FinishArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    success: bool
    report: str


class FinishingRobotTools(SharedSpaceTools):
    """RUA's robot tools plus `finish`, which ends the episode with a claimed outcome.

    SharedSpaceTools adds the two-arm scope, wait_for_human and the human guard when the
    episode asks for them (--arm left,right, --human-role, --guard); otherwise it is RobotTools.
    """

    finished: FinishArguments | None = None

    @property
    def tools(self) -> list[RobotToolSpec]:
        return [
            *super().tools,
            RobotToolSpec(
                name="finish",
                description="End the task. success: whether the task is achieved. Call alone.",
                parameters_schema=FinishArguments.model_json_schema(),
            ),
        ]

    async def execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None = None,
        *,
        expected_revision: int | None = None,
        expected_revisions: Mapping[str, int] | None = None,
    ) -> list[RobotToolResult]:
        if not any(call.name == "finish" for call in calls):
            return await super().execute(
                calls, wrap, expected_revision=expected_revision, expected_revisions=expected_revisions
            )
        try:
            if len(calls) != 1:
                raise ValueError("Call finish alone; this batch was not executed.")
            self.finished = FinishArguments.model_validate(calls[0].arguments)
        except ValueError as error:
            return [RobotToolResult(c, str(error), is_error=True, data=str(error)) for c in calls]
        return [RobotToolResult(calls[0], "finished", is_error=False, data={"finished": True})]


def share_space[T: SharedSpaceTools](robot: T, context: EpisodeContext, model: str | None) -> T:
    """The episode's arms, person role and guard on `robot` (a view when there are two arms)."""
    guard = guard_from_environment(context.cameras, model, context.guard)
    if context.guard and guard is None:
        context.log("guard_unavailable", reason="the guard needs a camera and a model")
    return robot.share_space(context.arms or (context.arm,), context.human_role, guard)


def default_client() -> Any:
    return genai.Client().aio


def count_usage(result: AgentResult, response: types.GenerateContentResponse) -> None:
    """Add one model call and its tokens to the episode's totals."""
    result.turns += 1
    usage = response.usage_metadata
    if usage is not None:
        result.input_tokens += usage.prompt_token_count or 0
        result.output_tokens += usage.candidates_token_count or 0


class ReactAgent:
    name = "react"
    tools_class: type[FinishingRobotTools] = FinishingRobotTools
    # Tools that move nothing: a turn of only these gets no fresh observation.
    still_tools: frozenset[str] = frozenset({"observe"})
    # Harness options (agents/gemini_harness.py), off here:
    effort: str | None = None  # Gemini thinking level: "low", "medium", "high", "xhigh"
    nudges = 0  # times a reply without any tool call is answered with "keep working"
    observe_first = True  # send a camera view before the first model call

    def __init__(self, model: str | None, client_factory: Callable[[], Any] = default_client) -> None:
        if not model:
            raise ValueError("The react agent needs --model (a Gemini model ID)")
        self.model = model
        self.client_factory = client_factory

    async def instructions(self, robot: RobotTools) -> str:
        notes = robot.shared_space_notes() if isinstance(robot, SharedSpaceTools) else ""
        intro = INSTRUCTIONS
        if isinstance(robot, SharedSpaceTools) and robot.two_arms:
            intro = intro.replace("one SO-101 robot arm", f"{len(robot.arms)} SO-101 robot arms", 1)
        return intro + json.dumps(await robot.context()) + notes

    def tools_for(self, context: EpisodeContext) -> FinishingRobotTools:
        robot = self.tools_class(context.station, context.lease, context.arm, context.cameras)
        robot = share_space(robot, context, self.model)
        # Cartesian targets only, as RUA's quickstart does.
        return robot.map_tools(filter_sequence_actions(lambda action: action != "joints"))

    async def opening(
        self, context: EpisodeContext, robot: FinishingRobotTools, client: Any, result: AgentResult
    ) -> list[types.Content]:
        """The conversation before the first action turn: the task instruction.

        Subclasses can spend model calls here (count them in `result`) and change
        the tools the action turns get; the config is built after this returns.
        """
        del robot, client, result
        return [types.Content(role="user", parts=[types.Part.from_text(text=context.instruction)])]

    def prepare(self, robot: FinishingRobotTools, context: EpisodeContext, result: AgentResult) -> None:
        """Called once the episode's tools and result exist, before the first turn."""
        del robot, context, result

    async def run(self, context: EpisodeContext) -> AgentResult:
        robot = self.tools_for(context)
        gemini_tools = GeminiRobotTools(robot)
        result = AgentResult()
        self.prepare(robot, context, result)
        nudges_left = self.nudges
        async with self.client_factory() as client:
            contents = await self.opening(context, robot, client, result)
            config = types.GenerateContentConfig(
                system_instruction=await self.instructions(robot),
                tools=gemini_tools.tools,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                thinking_config=types.ThinkingConfig(thinking_level=self.effort.upper())
                if self.effort
                else None,
            )
            observe_next = self.observe_first
            # hebbian-rua 0.1.11: commands carry the revisions of the view they were planned
            # from, so the station refuses a command made from a stale view.
            revisions: dict[str, int] = {}
            while result.turns < context.budget.max_turns:
                if observe_next:
                    observation = await gemini_tools.observe()
                    contents.append(observation.message)
                    revisions = dict(observation.revisions)
                response = await client.models.generate_content(
                    model=self.model, config=config, contents=contents
                )
                count_usage(result, response)
                turn = await gemini_tools.execute(response, expected_revisions=revisions)
                if turn.observed_revisions is not None:
                    revisions = dict(turn.observed_revisions)
                contents.extend(turn.messages)
                result.tool_calls += len(turn.results)
                context.log(
                    "turn",
                    text=response.text if turn.results == [] else None,
                    calls=[{"name": r.call.name, "arguments": r.call.arguments} for r in turn.results],
                    results=[{"is_error": r.is_error, "text": r.text[:2000]} for r in turn.results],
                )
                result.recoveries = getattr(robot, "recoveries", 0)
                result.yields = getattr(robot, "yields", 0)
                if robot.finished is not None:
                    result.claimed_success = robot.finished.success
                    result.report = robot.finished.report
                    return result
                left = context.budget.max_turns - result.turns
                if not turn.should_stop and not turn.results and nudges_left > 0 and left > 0:
                    nudges_left -= 1  # as *_harness resumes a CLI that went quiet
                    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=NUDGE.format(left=left))]))
                    context.log("nudge", left=left)
                    observe_next = False
                    continue
                if turn.should_stop or not turn.results:
                    result.report = response.text or "stopped without finishing"
                    return result
                observe_next = any(r.call.name not in self.still_tools for r in turn.results)
        result.report = "turn budget exhausted"
        return result
