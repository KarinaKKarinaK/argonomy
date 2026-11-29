"""Real-robot backend: an operator arranges each scene and judges the end state.

On hardware there is no privileged scene control, so `--backend real` replaces the
simulator's role with a person at the terminal:

- Before the arm resets, the operator clears its path.
- The operator places the objects as printed (meters in the robot's base frame:
  +X forward, +Y left), using physical stand-ins for the simulated ones.
- After the episode, the operator says whether the task was done as instructed.

Agents under test are unchanged: they see the robot only through RUA. Baselines
that read the simulator's true state (`scripted`, `search_oracle*`) cannot run here.
"""

import asyncio
import json
from collections.abc import Callable

from rua_eval.sim import SimControl
from rua_eval.tasks import Score, Setup, Task

PRIVILEGED_AGENTS = {"scripted", "search_oracle", "search_oracle_claude"}


def describe(scene: dict) -> str:
    """The scene as placing instructions: objects first, then any other fixtures."""
    lines = []
    for name, position in (scene.get("objects") or {}).items():
        x, y = position[0], position[1]
        lines.append(
            f"  {name}: x = {x * 1000:.0f} mm forward, y = {y * 1000:.0f} mm left"
        )
    rest = {key: value for key, value in scene.items() if key != "objects"}
    if rest:
        lines.append("  other fixtures (meters, base frame): " + json.dumps(rest))
    return "\n".join(lines) or "  (nothing to place)"


class OperatorControl(SimControl):
    """Stands in for the simulator's control: arrange() and state() ask the operator."""

    def __init__(self, ask: Callable[[str], str] = input) -> None:
        super().__init__("operator:")
        self.ask = ask

    def _request(self, method: str, path: str, body: dict | None) -> dict:
        raise RuntimeError("a real robot has no privileged scene control")

    async def arrange(self, scene: dict) -> dict:
        if "operator_setup" in scene:  # a free-form task: the operator sets the table
            prompt = (
                f"\nTask for the agent: {scene['operator_setup']}\n"
                "Set up the table for it, then press Enter (the agent starts). "
            )
        elif not scene:
            prompt = "\nClear the arm's path to its start pose, then press Enter (the arm will move). "
        else:
            prompt = (
                f"\nPlace the scene:\n{describe(scene)}\nPress Enter when it is ready. "
            )
        await asyncio.to_thread(self.ask, prompt)
        return {}

    async def state(self) -> dict:
        while True:
            answer = (
                (
                    await asyncio.to_thread(
                        self.ask, "\nWas the task done as instructed? [y/n] "
                    )
                )
                .strip()
                .lower()
            )
            if answer in {"y", "n"}:
                break
        note = await asyncio.to_thread(self.ask, "Note (optional): ")
        return {"operator_success": answer == "y", "note": note.strip()}


class FreeTask(Task):
    """`--instruction "..."`: any task, set up and judged by the operator. Seeds only repeat it."""

    difficulty = "custom"

    def __init__(self, instruction: str) -> None:
        self.name = "custom"
        self.instruction = instruction
        self.description = instruction

    def setup(self, seed: int) -> Setup:
        del seed
        return Setup(scene={"operator_setup": self.instruction}, instruction=self.instruction)

    def score(self, setup: Setup, state: dict) -> Score:
        raise NotImplementedError("wrapped in OperatorTask, which asks the operator")


class OperatorTask(Task):
    """A simulated task's instruction and layout, judged by the operator."""

    def __init__(self, task: Task) -> None:
        self.task = task
        self.name = task.name
        self.difficulty = task.difficulty
        self.description = task.description

    def setup(self, seed: int) -> Setup:
        return self.task.setup(seed)

    def score(self, setup: Setup, state: dict) -> Score:
        del setup
        success = bool(state.get("operator_success"))
        note = state.get("note") or ""
        return Score(
            success,
            float("inf"),
            "operator: "
            + ("done" if success else "not done")
            + (f" ({note})" if note else ""),
        )
