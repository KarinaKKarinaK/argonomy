"""`*_harness` on the Gemini API: the react loop with the harness rules.

`claude_code_harness` / `codex_harness` (agents/harness.py) wrap a CLI with three
rules taken from Embo-Harness. Here they wrap the `react` Gemini loop instead:

- **Effort:** Gemini's thinking level is raised to `high`.
- **No early give-up:** finish(success=false) is refused while at least
  `MIN_CALLS_LEFT` model calls remain, at most `REFUSALS` times (PersistentRobotTools).
  finish(success=true) is always accepted.
- **Nudges:** a reply with no tool call, which ends a `react` episode, is answered
  with the calls left and "keep working", at most `nudges` times. This stands in
  for the CLI version's "resume the same session".

The budget is model calls (`--max-turns`), as for `react`.
"""

from rua_eval.agents.base import AgentResult, EpisodeContext
from rua_eval.agents.harness import REFUSALS, PersistentRobotTools
from rua_eval.agents.react import FinishingRobotTools, ReactAgent


def keep_going_turns(robot: FinishingRobotTools, context: EpisodeContext, result: AgentResult) -> None:
    """Arm the give-up refusal, counting the episode's model calls as its budget."""
    if isinstance(robot, PersistentRobotTools):
        robot.refusals_left = REFUSALS
        robot.total_calls = context.budget.max_turns
        robot.calls_left = lambda: context.budget.max_turns - result.turns


class GeminiHarnessAgent(ReactAgent):
    name = "gemini_harness"
    tools_class = PersistentRobotTools
    effort = "high"
    nudges = 2

    def prepare(self, robot: FinishingRobotTools, context: EpisodeContext, result: AgentResult) -> None:
        keep_going_turns(robot, context, result)
