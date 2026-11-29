"""The retrieve scene's geometry, without the simulator.

The physics run (scripted baseline, 20/20) is in the README; these checks keep
the seeded layout inside the bounds that run relied on.
"""

import math

from rua_eval.tasks import (
    CUBE_HALF,
    HOOK_BAR_CENTER,
    HOOK_HANDLE_HALF_LENGTH,
    Retrieve,
)

TASK = Retrieve()
REACH = 0.465  # the tool point's farthest reach at table height, from preview_pose
GRASP_DOWN_REACH = 0.26  # pointing straight down, at grasp height
HANDLE_HALF_WIDTH = 0.012
BAR_HALF_LENGTH = 0.044


def layout(seed: int) -> tuple[list[float], list[float], list[float]]:
    setup = TASK.setup(seed)
    cube = setup.scene["objects"][setup.target["cube"]]
    return cube, setup.scene["objects"]["hook"], setup.target["zone"]


def test_cube_starts_out_of_reach_and_the_zone_is_within_it() -> None:
    for seed in range(50):
        cube, _, zone = layout(seed)
        assert math.hypot(*cube) - CUBE_HALF > REACH + 0.03
        assert math.hypot(*zone) + TASK.ZONE_HALF < REACH


def test_hook_can_pull_the_cube() -> None:
    for seed in range(50):
        cube, (hx, hy, yaw), _ = layout(seed)
        assert yaw == 0.0
        bar_x, bar_y = hx + HOOK_BAR_CENTER[0], hy + HOOK_BAR_CENTER[1]
        # The crossbar is just behind the cube and spans it with room to spare.
        assert 0 < bar_x - cube[0] - CUBE_HALF < 0.015
        assert bar_y - BAR_HALF_LENGTH < cube[1] - CUBE_HALF - 0.01
        assert bar_y + BAR_HALF_LENGTH > cube[1] + CUBE_HALF + 0.01
        # The handle passes beside the cube without touching it.
        assert hy - HANDLE_HALF_WIDTH - (cube[1] + CUBE_HALF) > 0.015
        # Its near end is within a straight-down grasp.
        assert hx - HOOK_HANDLE_HALF_LENGTH + 0.02 < GRASP_DOWN_REACH


def test_score() -> None:
    setup = TASK.setup(0)
    name, zone = setup.target["cube"], setup.target["zone"]

    def state(x: float, y: float, z: float = CUBE_HALF) -> dict:
        return {"objects": {name: {"position": [x, y, z]}}}

    assert TASK.score(setup, state(*zone)).success
    assert not TASK.score(setup, state(*setup.target["start"])).success
    held_up = state(*zone, z=0.1)  # above the square, not on the table
    assert not TASK.score(setup, held_up).success
