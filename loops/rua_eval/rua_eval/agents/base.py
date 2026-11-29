"""The interface every agent architecture implements."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from hebbian_rua import StationClient
from hebbian_rua.client.station_client import Lease

from rua_eval.sim import SimControl
from rua_eval.tasks import Setup


@dataclass(frozen=True)
class Budget:
    max_turns: int = 25  # model calls per episode
    max_seconds: float = 300.0  # wall clock per episode, enforced by the runner


@dataclass
class EpisodeContext:
    task: str
    instruction: str
    station: StationClient
    lease: Lease  # held by the runner; the arm is enabled and parked at the start pose
    arm: str
    cameras: list[str]
    budget: Budget
    model: str | None
    log: Callable[..., None]  # log(event, **fields) appends to the episode transcript
    # Privileged: true scene state. Only baselines may use these; agents under test
    # must work from RUA's observations, as on hardware.
    sim: SimControl
    setup: Setup
    # Two arms and a person (rua_eval/shared_space.py). arms: every arm the agent controls,
    # `arm` first; () means just `arm`. human_role: collaborator, coworker or supervisor.
    arms: tuple[str, ...] = ()
    human_role: str | None = None
    guard: bool = False  # stop every arm while a person is near the robot, during moves


@dataclass
class AgentResult:
    claimed_success: bool | None = None  # what the agent reported; None if it never finished
    report: str = ""
    turns: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    recoveries: int = 0  # uses of the recover tool, for agents that have it
    yields: int = 0  # moves the human guard stopped because a person came near


class Agent(Protocol):
    name: str

    async def run(self, context: EpisodeContext) -> AgentResult: ...
