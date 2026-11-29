"""A no-LLM baseline that reads true object positions from the simulator.

It shows whether a task is achievable through RUA's tools and that its scoring
works: an "upper bound" for perception, not for manipulation skill. It sends one
`action_sequence` tool call, the same path an LLM agent's calls take.
"""

import asyncio
import math
from dataclasses import dataclass

from hebbian_rua import RobotToolCall, RobotTools
from hebbian_rua.client.contract.station_api import (
    GraspOrientation,
    ProjectedPoseOutcome,
)
from hebbian_rua.client.station_client import Arm, WorldPositionMeters

from rua_eval.agents.base import AgentResult, EpisodeContext
from rua_eval.tasks import CUBE_HALF, HOOK_HANDLE_HALF_LENGTH, Setup, _outline

ABOVE = 0.06
DRAW_HEIGHT = 0.016  # under the 20 mm ink height; at 12 mm the gripper body hits the table near the base
PUSH_HEIGHT = 0.022  # contacts the 25 mm cube's upper half; the gripper clears the table
# Sort, found by probing the station. With the jaws pointing down, the moving jaw
# opens along jaw yaw + 180 degrees. The fixed jaw goes 19 mm from a nut's center
# on the base side, 12 mm up, so the moving jaw closes from outside and pulls the
# nut onto it. Near the base, the solver's own orientation tilts the gripper back
# into the shoulder, so nut waypoints ask for a near-vertical approach instead.
NUT_GRASP_BEHIND = 0.019
NUT_GRASP_HEIGHT = 0.012
NUT_OPENING = 0.5
CARRY_HEIGHT = 0.075  # clears the basket's 45 mm walls; a vertical lift to 110 mm hits a joint limit
DROP_HEIGHT = 0.07
NUT_TILTS_DEGREES = (0, 10, 20, 30, 40, 50, 60)  # outward from vertical, tried in order
# Retrieve: grasp the hook's handle from straight above, the only orientation that
# can close the jaws across a handle lying along the reach direction (tilted, the
# jaw yaw must follow the reach), then drag it back toward the base. Straight
# down reaches about 260 mm out at these heights, so the drag goes in strokes:
# pull, let go, grasp again farther along the handle, pull again.
HOOK_GRASP_IN = 0.02  # from the handle's near end along it
HOOK_GRASP_BESIDE = 0.016  # tool point (the fixed jaw's inner face) to the handle's center, on its -Y side
HOOK_GRASP_HEIGHT = 0.012
HOOK_ABOVE = 0.04
HOOK_OPENING = 0.5
HOOK_JAW_YAW = 270.0  # pointing down, the moving jaw opens along yaw + 180: toward +Y
PULL_TO_X = 0.17  # nearer the base, the gripper body meets the table at grasp height
PULL_SPACING = 0.01
MOVE = 60.0  # degrees per second; full speed from the start pose trips the effort guard
SLOW = 40.0  # degrees per second


@dataclass(frozen=True)
class Waypoint:
    position: tuple[float, float, float] | None = None  # meters
    gripper: float | None = None
    speed: float | None = None
    orientation: dict | None = None  # a GraspOrientation; None asks the station for one


class ScriptedAgent:
    name = "scripted"

    def __init__(self, model: str | None = None) -> None:
        del model  # no model

    async def run(self, context: EpisodeContext) -> AgentResult:
        state = await context.sim.state()
        if context.task == "sort":
            plan = await self._plan_sort(context, state)
        else:
            plan = getattr(self, f"_plan_{context.task}")(context.setup, state)
        steps = await self._steps(context, plan)
        robot = RobotTools(context.station, context.lease, context.arm, context.cameras)
        call = RobotToolCall("scripted-0", "action_sequence", {"steps": steps})
        context.log("tool_call", name=call.name, arguments=call.arguments)
        [result] = await robot.execute([call])
        context.log("tool_result", is_error=result.is_error, text=result.text)
        return AgentResult(
            claimed_success=not result.is_error, report=result.text[:400], tool_calls=1
        )

    async def _steps(self, context: EpisodeContext, plan: list[Waypoint]) -> list[dict]:
        """Ask the station for a reachable orientation at each waypoint."""
        arm = context.station.arm(context.arm)
        positions = [w.position for w in plan if w.position is not None and w.orientation is None]
        previews = await asyncio.gather(
            *(arm.preview_pose(WorldPositionMeters(list(p))) for p in positions)
        )
        quaternions = iter(_quaternion(p) for p in previews)
        steps = []
        for waypoint in plan:
            step: dict = {}
            if waypoint.position is not None:
                orientation = waypoint.orientation or {"quaternion": next(quaternions)}
                step["movement"] = {
                    "position_mm": [round(1000 * v, 1) for v in waypoint.position],
                    "orientation": orientation,
                    "max_joint_speed_degrees_per_second": waypoint.speed,
                }
            if waypoint.gripper is not None:
                step["gripper_opening"] = waypoint.gripper
            steps.append(step)
        return steps

    def _plan_touch(self, setup: Setup, state: dict) -> list[Waypoint]:
        x, y, z = state["objects"][setup.target["cube"]]["position"]
        top = z + CUBE_HALF
        return [Waypoint((x, y, top + ABOVE), gripper=0.0), Waypoint((x, y, top + 0.02), speed=SLOW)]

    def _plan_push(self, setup: Setup, state: dict) -> list[Waypoint]:
        cx, cy, _ = state["objects"][setup.target["cube"]]["position"]
        zx, zy = setup.target["zone"]
        length = math.hypot(zx - cx, zy - cy)
        ux, uy = (zx - cx) / length, (zy - cy) / length
        behind = (cx - 0.04 * ux, cy - 0.04 * uy)
        end = (zx - 0.005 * ux, zy - 0.005 * uy)
        # Moves between waypoints follow joint-space arcs, so a single long move
        # sweeps past the cube; waypoints every centimeter keep the push on its line.
        count = max(1, round(math.dist(behind, end) / 0.01))
        line = [
            (behind[0] + (end[0] - behind[0]) * k / count, behind[1] + (end[1] - behind[1]) * k / count)
            for k in range(1, count + 1)
        ]
        return [
            Waypoint((*behind, ABOVE), gripper=0.0),
            Waypoint((*behind, PUSH_HEIGHT), speed=SLOW),
            *(Waypoint((*point, PUSH_HEIGHT), speed=SLOW) for point in line),
            Waypoint((*end, ABOVE)),
        ]

    def _plan_draw(self, setup: Setup, state: dict) -> list[Waypoint]:
        del state
        outline = _outline(setup.target["shape"], tuple(setup.target["center"]), setup.target["size"])
        first = outline[0]
        return [
            Waypoint((*first, 0.04), gripper=0.0),
            *(Waypoint((*point, DRAW_HEIGHT), speed=SLOW) for point in outline),
            Waypoint((*outline[-1], 0.04)),
        ]

    def _plan_stack(self, setup: Setup, state: dict) -> list[Waypoint]:
        # The tool point is the fixed jaw's tip and the moving jaw closes from the far
        # side, so the fixed jaw goes just behind the cube along the reach direction.
        tx, ty, _ = state["objects"][setup.target["top"]]["position"]
        bx, by, bz = state["objects"][setup.target["base"]]["position"]
        heading = math.atan2(ty, tx)
        behind = (tx - 0.025 * math.cos(heading), ty - 0.025 * math.sin(heading))
        over_base = (bx - 0.025 * math.cos(heading), by - 0.025 * math.sin(heading))
        place_height = bz + CUBE_HALF + 2 * CUBE_HALF + 0.01
        return [
            Waypoint((*behind, ABOVE), gripper=0.8),
            Waypoint((*behind, 0.014), speed=SLOW),
            Waypoint(gripper=0.0),
            Waypoint((*behind, 0.10)),
            Waypoint((*over_base, place_height + 0.03)),
            Waypoint((*over_base, place_height), speed=SLOW),
            Waypoint(gripper=0.8),
            Waypoint((*over_base, 0.10)),
        ]

    def _plan_retrieve(self, setup: Setup, state: dict) -> list[Waypoint]:
        hx, hy, _ = state["objects"]["hook"]["position"]  # the handle's center; the hook lies along +X
        cube_x = state["objects"][setup.target["cube"]]["position"][0]
        grasp_x, grasp_y = hx - HOOK_HANDLE_HALF_LENGTH + HOOK_GRASP_IN, hy - HOOK_GRASP_BESIDE
        distance = cube_x - setup.target["zone"][0]
        strokes = math.ceil(distance / (grasp_x - PULL_TO_X))
        stroke = distance / strokes
        down = {"approach": [0.0, 0.0, -1.0], "jaw_yaw_degrees": HOOK_JAW_YAW}
        count = max(1, round(stroke / PULL_SPACING))
        plan = []
        for _ in range(strokes):  # each grasp lands at the same x, farther along the moved handle
            plan += [
                Waypoint((grasp_x, grasp_y, HOOK_ABOVE), gripper=HOOK_OPENING, speed=MOVE, orientation=down),
                Waypoint((grasp_x, grasp_y, HOOK_GRASP_HEIGHT), speed=SLOW, orientation=down),
                Waypoint(gripper=0.0),
                *(
                    Waypoint((grasp_x - stroke * k / count, grasp_y, HOOK_GRASP_HEIGHT), speed=SLOW, orientation=down)
                    for k in range(1, count + 1)
                ),
                Waypoint(gripper=HOOK_OPENING),
                Waypoint((grasp_x - stroke, grasp_y, HOOK_ABOVE), speed=SLOW, orientation=down),
            ]
        return plan

    async def _plan_sort(self, context: EpisodeContext, state: dict) -> list[Waypoint]:
        setup = context.setup
        arm = context.station.arm(context.arm)
        basket = tuple(setup.target["basket"])
        plan = []
        for name in setup.target["faulty"]:
            x, y, _ = state["objects"][name]["position"]
            heading = math.atan2(y, x)
            jaw_yaw = heading + math.pi
            grasp = (x - NUT_GRASP_BEHIND * math.cos(heading), y - NUT_GRASP_BEHIND * math.sin(heading))
            heights = (ABOVE, NUT_GRASP_HEIGHT, CARRY_HEIGHT)
            orientation = await _reachable_grasp(arm, [(*grasp, z) for z in heights], heading, jaw_yaw)
            plan += [
                Waypoint((*grasp, ABOVE), gripper=NUT_OPENING, speed=MOVE, orientation=orientation),
                Waypoint((*grasp, NUT_GRASP_HEIGHT), speed=SLOW, orientation=orientation),
                Waypoint(gripper=0.0),
                Waypoint((*grasp, CARRY_HEIGHT), speed=SLOW, orientation=orientation),
                Waypoint((*basket, CARRY_HEIGHT), speed=MOVE),
                Waypoint((*basket, DROP_HEIGHT), speed=SLOW),
                Waypoint(gripper=0.8),
                Waypoint((*basket, CARRY_HEIGHT), speed=SLOW),
            ]
        return plan


async def _reachable_grasp(
    arm: Arm, positions: list[tuple[float, float, float]], heading: float, jaw_yaw: float
) -> dict | None:
    """The most vertical approach, tilted outward along `heading`, that reaches every position."""
    for tilt in map(math.radians, NUT_TILTS_DEGREES):
        approach = [math.sin(tilt) * math.cos(heading), math.sin(tilt) * math.sin(heading), -math.cos(tilt)]
        orientation = GraspOrientation(approach=approach, jaw_yaw_degrees=math.degrees(jaw_yaw))
        previews = await asyncio.gather(*(arm.preview_pose(list(p), orientation) for p in positions))
        outcomes = [getattr(preview, "outcome", None) for preview in previews]
        if all(isinstance(o, ProjectedPoseOutcome) and o.within_tolerance for o in outcomes):
            return {"approach": approach, "jaw_yaw_degrees": math.degrees(jaw_yaw)}
    return None  # let the station choose; the pick may then fail

def _quaternion(preview: object) -> list[float]:
    outcome = getattr(preview, "outcome", None)
    if isinstance(outcome, ProjectedPoseOutcome):
        return list(outcome.pose.quaternion)
    raise RuntimeError(f"No reachable orientation: {preview}")
