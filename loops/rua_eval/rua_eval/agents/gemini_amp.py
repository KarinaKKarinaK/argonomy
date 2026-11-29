"""`*_amp` on the Gemini API: AMP1-style code as policy, with the harness rules.

`codex_amp` / `claude_code_amp` (agents/code.py) give a CLI one `python` tool plus
`finish`. The robot is reached from the model's own code as `robot.<tool>(...)`
in a sandboxed persistent kernel, and images arrive only through `show()`. This
agent keeps all of that (CodeRobotTools, Kernel, the AMP1 prompt) and, like
`*_amp` on `*_harness`, builds on `gemini_harness`: thinking level high, early
give-up refused, nudges when it stops without a tool call.

Not carried over: the practice workspace and debrief (`*_amp_practice`).
"""

import json
import tempfile
import time
from pathlib import Path

from google.genai import types
from hebbian_rua import RobotTools

from rua_eval.agents.base import AgentResult, EpisodeContext
from rua_eval.agents.code import PROMPT, CodeRobotTools, Kernel, sdk_reference
from rua_eval.agents.gemini_harness import GeminiHarnessAgent
from rua_eval.agents.react import FinishingRobotTools
from rua_eval.shared_space import guard_from_environment


def kernel_notes(robot: CodeRobotTools) -> str:
    """Two-arm and person notes, phrased for robot.<tool>(...) calls in the kernel."""
    inner = robot.inner
    notes = inner.shared_space_notes() if hasattr(inner, "shared_space_notes") else ""
    if not notes:
        return ""
    return "\n\n## Arms and people\n(These tools are `robot.<tool>(...)` in your kernel.)" + notes


class GeminiAmpAgent(GeminiHarnessAgent):
    name = "gemini_amp"
    tools_class = CodeRobotTools
    # python returns its own output and the images it show()s; no view is sent automatically.
    still_tools = frozenset({"python", "observe", "finish"})
    observe_first = False  # as AMP1: no image until the model's own code show()s one

    def tools_for(self, context: EpisodeContext) -> FinishingRobotTools:
        robot = CodeRobotTools(context.station, context.lease, context.arm, context.cameras)
        # Only the kernel's robot tools (robot.inner) take the arms, role and guard; the
        # model-facing tools stay python + finish.
        guard = guard_from_environment(context.cameras, self.model, context.guard)
        robot.arms, robot.role, robot.guard = context.arms or (context.arm,), context.human_role, guard
        robot.log = context.log
        robot.deadline = time.monotonic() + context.budget.max_seconds
        robot.kernel = Kernel(self._directory, robot.robot_call)
        self._robot = robot
        return robot

    async def instructions(self, robot: RobotTools) -> str:
        assert isinstance(robot, CodeRobotTools)
        return (
            PROMPT.read_text()
            .replace("{workspace}", "")
            .replace("{tools}", sdk_reference(robot.inner))
            .replace("{context}", json.dumps(await robot.inner.context()))
        ) + kernel_notes(robot)

    async def opening(
        self, context: EpisodeContext, robot: FinishingRobotTools, client: object, result: AgentResult
    ) -> list[types.Content]:
        del robot, client, result
        text = f"The episode is ready. Instruction: {context.instruction}\nBegin by looking at the scene."
        return [types.Content(role="user", parts=[types.Part.from_text(text=text)])]

    async def run(self, context: EpisodeContext) -> AgentResult:
        with tempfile.TemporaryDirectory(prefix="rua-eval-amp-") as directory:
            self._directory = Path(directory)
            self._robot: CodeRobotTools | None = None
            try:
                return await super().run(context)
            finally:
                if self._robot is not None and self._robot.kernel is not None:
                    await self._robot.kernel.close()
