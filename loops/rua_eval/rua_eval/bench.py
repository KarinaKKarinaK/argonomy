"""SO-101 Bench backend: tasks from the bench's val set, scored by the bench's own judge.

The Isaac plant (../so101_bench_sim/adapter/isaac_plant.py) owns the env, resets it to a
val-set episode and judges it. `seed` here means a val-set row index, so `--seeds 0-4`
runs rows 0 to 4. Only the evaluator talks to this control server; agents under test see
the robot through RUA alone.
"""

import asyncio
import json
import urllib.error
import urllib.request

from rua_eval.sim import SimControl
from rua_eval.tasks import Score, Setup, Task

DEFAULT_BENCH_CONTROL = "http://127.0.0.1:8782"
BENCH_CAMERAS = ["overhead", "wrist"]
# RUA's joint limits (rua/robots/so101/robot.urdf, elbow upper cut to the bench's) for the arm joints.
RUA_LIMITS = [(-1.91986, 1.91986), (-1.74533, 1.74533), (-1.69, 1.56), (-1.65806, 1.65806), (-2.74385, 2.84121)]
START_MARGIN = 0.05  # the bench's start pose is up to 0.03 rad outside RUA's limits (shoulder_lift); stay inside


class BenchControl(SimControl):
    """Scene control for the Isaac plant: arrange() resets an episode, state() judges it."""

    timeout = 600  # /settle steps the sim for several seconds of episode time, ~0.2 s wall per 30 Hz step

    def __init__(self, url: str = DEFAULT_BENCH_CONTROL) -> None:
        super().__init__(url)

    async def start_joints(self) -> list[float]:
        """The bench's start pose in RUA's joint order, for the arm's reset."""
        pose = (await asyncio.to_thread(self._request, "GET", "/start_pose", None))["start_pose_rad"]
        joints = [pose[name] for name in ("Rotation", "Pitch", "Elbow", "Wrist_Pitch", "Wrist_Roll")]
        return [min(max(q, low + START_MARGIN), high - START_MARGIN) for q, (low, high) in zip(joints, RUA_LIMITS, strict=True)]

    async def episodes(self) -> list[dict]:
        return await asyncio.to_thread(self._request, "GET", "/episodes", None)

    async def arrange(self, scene: dict) -> dict:
        """Reset the scene to val-set row scene["episode"]; the arm stays where it is."""
        return await asyncio.to_thread(self._request, "POST", "/reset", scene)

    async def state(self) -> dict:
        """Let the bench's success and failure confirmations run out, then return its verdict."""
        return await asyncio.to_thread(self._request, "POST", "/settle", {})


class BenchTask(Task):
    name = "bench"
    difficulty = "bench"
    description = "A SO-101 Bench val-set episode (bin, next to, between, move); seed = val-set row."

    def __init__(self, control_url: str = DEFAULT_BENCH_CONTROL) -> None:
        self.control_url = control_url
        self._episodes: dict[int, dict] | None = None

    def _lookup(self, seed: int) -> dict:
        if self._episodes is None:
            try:
                rows = SimControl(self.control_url)._request("GET", "/episodes", None)
            except (urllib.error.URLError, OSError) as error:
                raise RuntimeError(f"The Isaac plant's control server is not reachable at {self.control_url}") from error
            self._episodes = {row["episode"]: row for row in rows}
        if seed not in self._episodes:
            raise ValueError(f"val-set row {seed} is not served; the plant has {sorted(self._episodes)}")
        return self._episodes[seed]

    def setup(self, seed: int) -> Setup:
        row = self._lookup(seed)
        instruction = f"{row['instruction']}\n\n{row['rules']}"
        return Setup(scene={"episode": seed}, instruction=instruction, target={"task_family": row["task_family"]})

    def score(self, setup: Setup, state: dict) -> Score:
        terminal = state.get("terminal")
        if terminal is None:
            return Score(False, float("inf"), "not finished: " + json.dumps({"elapsed_s": state.get("elapsed_s")}))
        reason = terminal.get("termination_reason")
        extra = terminal.get("failure_type")
        return Score(bool(terminal.get("success")), float("inf"), f"{reason}" + (f" ({extra})" if extra else ""))
