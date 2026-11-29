"""Claude Code and Codex with an Embo-Harness-style loop around the CLI.

The plain `claude_code` and `codex` agents run the CLI once: when it stops
replying, or calls finish(success=false) after a few tries, the episode ends.
On `retrieve`, Codex gave up after 10 to 12 of its 40 calls on two seeds out of
three. Embo-Harness keeps the model working until the environment says the task
is over. These variants do what fits RUA, where nothing privileged says whether
the task is done:

- **Effort:** the CLI's reasoning effort is raised. Embo's table: GPT-6-astra
  at xhigh scored 65% against 58% at medium.
- **No early give-up:** finish(success=false) is refused while plenty of the
  budget remains, at most `REFUSALS` times. finish(success=true) is always
  accepted, so the agent's claims are still checked only by the physics score.
- **Nudges:** if the CLI stops without calling finish, the same session is
  resumed with a reminder of the calls left, at most `nudges` times.
"""

import contextlib
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from pathlib import Path

from hebbian_rua import RobotToolCall, RobotToolResult
from hebbian_rua.client.llm.robot_tools import CallWrapper

from rua_eval.agents.base import EpisodeContext
from rua_eval.agents.cli import ClaudeCodeAgent, CodexAgent
from rua_eval.agents.react import FinishingRobotTools
from rua_eval.bridge import ToolBridge

REFUSALS = 2
MIN_CALLS_LEFT = 8  # below this, giving up is accepted
GIVE_UP_REFUSAL = (
    "Not accepted yet: {left} of {total} tool calls remain. Before giving up, observe, "
    "work out from the images why the last attempts failed, and try a clearly different "
    "approach: another grasp point, orientation, height, order of steps, or object on "
    "the table to use. finish(success=false) is accepted once fewer than {floor} calls "
    "remain or after {refusals} such reminders ({used} given so far)."
)


class PersistentRobotTools(FinishingRobotTools):
    refusals_left = 0
    calls_left: Callable[[], int] = staticmethod(lambda: 0)
    total_calls = 0

    async def execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None = None,
        *,
        expected_revision: int | None = None,
        expected_revisions: Mapping[str, int] | None = None,
    ) -> list[RobotToolResult]:
        arguments = calls[0].arguments if len(calls) == 1 else None
        if (
            isinstance(arguments, dict)
            and calls[0].name == "finish"
            and arguments.get("success") is False
            and self.refusals_left > 0
            and self.calls_left() >= MIN_CALLS_LEFT
        ):
            self.refusals_left -= 1
            text = GIVE_UP_REFUSAL.format(
                left=self.calls_left(), total=self.total_calls, floor=MIN_CALLS_LEFT,
                refusals=REFUSALS, used=REFUSALS - self.refusals_left,
            )  # fmt: skip
            return [RobotToolResult(calls[0], text, is_error=True, data=text)]
        return await super().execute(
            calls,
            wrap,
            expected_revision=expected_revision,
            expected_revisions=expected_revisions,
        )


def keep_going(robot: FinishingRobotTools, bridge: ToolBridge) -> None:
    if isinstance(robot, PersistentRobotTools):
        robot.refusals_left = REFUSALS
        robot.total_calls = bridge.max_calls
        robot.calls_left = lambda: bridge.max_calls - bridge.calls


class ClaudeCodeHarnessAgent(ClaudeCodeAgent):
    name = "claude_code_harness"
    tools_class = PersistentRobotTools
    effort = "high"
    nudges = 2

    @contextlib.asynccontextmanager
    async def episode(
        self,
        robot: FinishingRobotTools,
        bridge: ToolBridge,
        directory: Path,
        context: EpisodeContext,
    ) -> AsyncGenerator[None]:
        del directory, context
        keep_going(robot, bridge)
        yield


class CodexHarnessAgent(CodexAgent):
    name = "codex_harness"
    tools_class = PersistentRobotTools
    effort = "high"
    nudges = 2

    @contextlib.asynccontextmanager
    async def episode(
        self,
        robot: FinishingRobotTools,
        bridge: ToolBridge,
        directory: Path,
        context: EpisodeContext,
    ) -> AsyncGenerator[None]:
        del directory, context
        keep_going(robot, bridge)
        yield


class CodexHarnessJointsAgent(CodexHarnessAgent):
    """codex_harness whose action_sequence steps may also give joint targets.

    Embo's table found joint actions slightly ahead of end-effector ones (48% vs
    45% for deltas). RUA has absolute targets only, so this is joint vs pose.
    """

    name = "codex_harness_joints"
    joints = True
