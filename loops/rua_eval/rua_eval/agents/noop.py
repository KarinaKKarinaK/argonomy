"""Plumbing check: finishes at once without moving, claiming failure. Should score 0 on every task."""

from rua_eval.agents.base import AgentResult, EpisodeContext


class NoopAgent:
    name = "noop"

    def __init__(self, model: str | None) -> None:
        self.model = model

    async def run(self, context: EpisodeContext) -> AgentResult:
        context.log("noop", instruction=context.instruction)
        return AgentResult(claimed_success=False, report="did nothing")
