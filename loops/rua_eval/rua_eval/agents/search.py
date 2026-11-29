"""Test-time search + memory + verification, for pick-into-basket tasks (sort).

The architecture from docs/Notes_for_thang.md. The model plans; the loop checks:

    perceive → model: which objects to move
    for each object:
        model: K grasp candidates (given marked images and this object's memory)
        → RUA preview_pose: grasp reachable, with an approach and a lift
          (lower or tilted fallbacks when the default heights are not)?
        → geometry: object between the jaws (fixed jaw 15-28 mm from its center),
          at a grasp height, jaws clear of other objects?
        → drop repeats of failed grasps; take the model's best survivor
        → execute → verify the lift → carry → verify the basket
        → on failure: recover if tripped, back off, remember why, ask again

Perception is an oracle (rua_eval/perception.py): positions come from the
simulator under anonymous ids, and the model still has to tell from the images
what each object is. Verification reads the same oracle poses plus the measured
gripper opening. So this agent measures planning, search and memory with
perception solved; it is not comparable with agents that see camera images only.
"""

import asyncio
import json
import math
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from hebbian_rua import RobotToolCall, RobotTools
from hebbian_rua.client.contract.station_api import (
    ArmState,
    GraspOrientation,
    ProjectedPoseOutcome,
)
from pydantic import BaseModel, ConfigDict, Field

from rua_eval.agents.base import AgentResult, EpisodeContext
from rua_eval.agents.recovery import power_cycle
from rua_eval.models import ClaudeCliModel, GeminiModel, Model, ModelError, parse_json
from rua_eval.perception import Basket, Perception, SeenObject, crop_sheet, mark

K = 4  # candidates per model call
MAX_ATTEMPTS_PER_OBJECT = 5
ABOVE_CLEARANCE = 0.045  # above the grasp point before descending, meters
MIN_ABOVE_HEIGHT = 0.06
# Fallbacks the loop tries when a waypoint it chose is out of reach; the grasp pose
# itself is always the model's. Lower approach heights keep the descent vertical;
# the lift may tilt outward and end lower, still clearing the 45 mm basket walls.
ABOVE_HEIGHTS = (0.06, 0.05, 0.04, 0.032)
MIN_DESCENT = 0.02
LIFT_HEIGHTS = (0.075, 0.068, 0.06)
LIFT_EXTRA_TILTS = (0.0, 10.0, 20.0, 30.0)
MAX_TILT = 60.0
CARRY_HEIGHT = 0.075  # over the basket: clears its 45 mm walls
DROP_HEIGHT = 0.07
MOVE_SPEED = 60.0  # degrees per second; full speed trips the effort guard
SLOW_SPEED = 40.0
RELEASE_OPENING = 0.8
LIFTED_HEIGHT = 0.03  # an object's center this high is off the table
CLOSED_EMPTY = 0.02  # measured gripper opening at or below this: the jaws met nothing
TRIP_SETTLE_SECONDS = 0.5
# Geometry check, millimeters: where the object center may sit relative to the
# tool point (the fixed jaw tip), along the moving jaw's side and across it. Below
# 15 mm the fixed jaw comes down on the nut itself (its corners reach 14 mm): in the
# first 20-seed run, 28 of 52 grasps chosen under 13 mm tripped, and none of 3 at 15-20.
ALONG_RANGE_MM = (15.0, 28.0)
MAX_LATERAL_MM = 8.0
MIN_GRASP_HEIGHT_MM = 8.0
JAW_REACH_MM = 45.0  # the open moving jaw's span from the tool point
MIN_CLEARANCE_MM = 18.0  # from another object's center to the jaw span
REPEAT_POSITION_MM = 3.0
REPEAT_ANGLE_DEGREES = 10.0

SYSTEM_CLASSIFY = (
    "You are the perception and task-planning module of a robot arm. You get a task "
    "instruction, the objects the robot's perception found, and camera images in which "
    "each object is ringed and labeled with its id. Reply with JSON only."
)
ROBOT_FACTS = """You plan grasps for one SO-101 robot arm with a two-jaw gripper. Reply with JSON only.

Facts (millimeters and degrees):
- World frame: +X forward from the arm base, +Y left, +Z up. The table top is z = 0; the base is at the origin.
- The tool point is the tip of the gripper's fixed jaw. A candidate sets where the tool point is when the jaws close.
- approach_tilt_degrees: 0 points the jaws straight down; larger values tilt them outward, away from the base. Prefer 0; the system checks reach and tells you if a pose is out of reach.
- jaw_yaw_degrees: the direction of the jaws' closing axis in the world XY plane (0 = +X, 90 = +Y). With the jaws pointing down, the moving jaw opens on the side at jaw_yaw + 180 degrees from the tool point and swings back toward the fixed jaw to close. So the object must lie on the jaw_yaw + 180 side of the tool point, centered across the closing axis.
- Keep the fixed jaw clear of the object: put the tool point 15 to 28 mm from the object's center (a hex nut's corners reach 14 mm from its center; closer, the fixed jaw lands on the nut and trips the safety stop).
- Closed, the jaw tips are about 16 mm apart along the closing axis. gripper_opening (0 to 1) sets how wide the moving jaw opens; 0.5 clears objects up to about 40 mm.
- The tool point's z must be below the object's top, so the jaws overlap it, and at least 8 mm, because the gripper body touches the table lower than that. Any contact with the table or other objects trips a safety stop.
- The hex nuts are 24 mm across flats, 13 mm tall, with a 16 mm hole through the middle.
- The system carries a grasped object to the basket and releases it; you only plan the grasp."""


class Candidate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tool_point_mm: list[float] = Field(min_length=3, max_length=3)
    approach_tilt_degrees: float = Field(default=0.0, ge=0.0, le=60.0)
    jaw_yaw_degrees: float
    gripper_opening: float = Field(default=0.5, ge=0.2, le=1.0)
    why: str = ""


class CandidatesReply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    candidates: list[Candidate] = Field(min_length=1)


class ClassifyReply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    move: list[str]
    keep: list[str] = []
    why: str = ""


@dataclass
class Attempt:
    """One grasp try on one object, as remembered and shown to the model."""

    number: int
    candidate: dict
    outcome: str  # "lifted", "in_basket", or a failure label
    detail: str


@dataclass
class Memory:
    attempts: dict[str, list[Attempt]] = field(default_factory=dict)
    rejected: dict[str, list[str]] = field(default_factory=dict)  # candidates the checks refused, latest round

    def for_object(self, object_id: str) -> list[dict]:
        return [asdict(a) for a in self.attempts.get(object_id, [])]

    def lessons(self, object_id: str) -> list[dict]:
        """What worked or failed on other objects this episode."""
        return [asdict(a) | {"object": other} for other, tries in self.attempts.items() if other != object_id for a in tries]


@dataclass(frozen=True)
class Waypoints:
    """Reachable approach and lift poses for a candidate's grasp."""

    above: float  # meters, same orientation as the grasp
    lift: float  # meters
    lift_tilt_degrees: float


def _angle_gap(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def _approach(point: tuple[float, float], tilt_degrees: float) -> list[float]:
    heading = math.atan2(point[1], point[0])
    tilt = math.radians(tilt_degrees)
    return [math.sin(tilt) * math.cos(heading), math.sin(tilt) * math.sin(heading), -math.cos(tilt)]


def geometry_problem(candidate: Candidate, target: SeenObject, others: list[SeenObject]) -> str | None:
    """Why the object would not end up between the jaws, or the jaws would hit something; None if fine."""
    tx, ty, tz = candidate.tool_point_mm
    ox, oy, _ = target.position_mm
    side = math.radians(candidate.jaw_yaw_degrees + 180)
    ux, uy = math.cos(side), math.sin(side)
    dx, dy = ox - tx, oy - ty
    along, lateral = dx * ux + dy * uy, dx * uy - dy * ux
    if not ALONG_RANGE_MM[0] <= along <= ALONG_RANGE_MM[1] or abs(lateral) > MAX_LATERAL_MM:
        return (
            f"object center would be {along:.0f} mm along the moving-jaw side and {lateral:.0f} mm across it; "
            f"needs {ALONG_RANGE_MM[0]:.0f} to {ALONG_RANGE_MM[1]:.0f} along and within {MAX_LATERAL_MM:.0f} across"
        )
    top = 1000 * target.height
    if not MIN_GRASP_HEIGHT_MM <= tz <= top:
        return f"tool z {tz:.0f} mm is outside {MIN_GRASP_HEIGHT_MM:.0f} to {top:.0f} mm (table clearance to object top)"
    for other in others:
        px, py, _ = other.position_mm
        t = max(0.0, min(JAW_REACH_MM, (px - tx) * ux + (py - ty) * uy))
        gap = math.hypot(px - (tx + t * ux), py - (ty + t * uy))
        if gap < MIN_CLEARANCE_MM:
            return f"the jaws would pass {gap:.0f} mm from {other.id}"
    return None


def is_repeat(candidate: Candidate, attempts: list[Attempt]) -> int | None:
    """The number of a failed attempt this candidate repeats, if any."""
    for attempt in attempts:
        if attempt.outcome in ("lifted", "in_basket"):
            continue
        previous = attempt.candidate
        if (
            math.dist(candidate.tool_point_mm, previous["tool_point_mm"]) < REPEAT_POSITION_MM
            and _angle_gap(candidate.jaw_yaw_degrees, previous["jaw_yaw_degrees"]) < REPEAT_ANGLE_DEGREES
            and abs(candidate.approach_tilt_degrees - previous["approach_tilt_degrees"]) < 5
        ):
            return attempt.number
    return None


def sequence_problem(text: str) -> str | None:
    """None if an action_sequence completed; otherwise its first unfinished step, briefly."""
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        return text[:300]
    if result.get("phase", {}).get("state") == "completed":
        return None
    for step in result.get("steps", []):
        for entry in step:
            record = entry.get("record", {})
            completion = record.get("completion", {})
            if record.get("pose_limited"):
                return f"{record.get('label')}: pose limited: {record['pose_limited'].get('advice', '')[:240]}"
            if completion.get("outcome") not in (None, "completed"):
                return f"{record.get('label')}: {completion.get('outcome')}: {str(completion.get('detail', ''))[:240]}"
    return str(result.get("phase", {}).get("failure", "stopped"))[:300]


class SearchAgent:
    """Model-agnostic; subclasses choose the backend."""

    name = "search_oracle"
    model_factory: Callable[[str | None], Model] = GeminiModel

    def __init__(self, model: str | None) -> None:
        self.model_name = model

    async def run(self, context: EpisodeContext) -> AgentResult:
        episode = _Episode(context, type(self).model_factory(self.model_name))
        return await episode.run()


class SearchClaudeAgent(SearchAgent):
    name = "search_oracle_claude"
    model_factory = ClaudeCliModel


class _Episode:
    def __init__(self, context: EpisodeContext, model: Model) -> None:
        self.context, self.model = context, model
        self.station, self.arm_name = context.station, context.arm
        self.robot = RobotTools(context.station, context.lease, context.arm, context.cameras)
        self.result = AgentResult()
        self.memory = Memory()
        self.perception: Perception | None = None
        self._to_move: list[str] = []

    # -- model calls -------------------------------------------------------

    async def _ask[Parsed: BaseModel](self, system: str, text: str, images: list[tuple[str, bytes]], schema: type[Parsed]) -> Parsed:
        """One model call, retried once on an unparsable reply; each try counts as a turn."""
        error: ModelError | None = None
        for _ in range(2):
            if self.result.turns >= self.context.budget.max_turns:
                raise ModelError("model call budget exhausted")
            self.result.turns += 1
            reply = await self.model.ask(system, text, images)
            self.result.input_tokens += reply.input_tokens
            self.result.output_tokens += reply.output_tokens
            self.context.log("model", schema=schema.__name__, reply=reply.text[:3000])
            try:
                return parse_json(reply.text, schema)
            except ModelError as parse_error:
                error = parse_error
                text += f"\n\nYour previous reply could not be parsed ({parse_error}). Reply with the JSON object only."
        assert error is not None
        raise error

    # -- perception ---------------------------------------------------------

    async def _see(self) -> tuple[list[SeenObject], Basket]:
        state = await self.context.sim.state()  # oracle perception; see the module docstring
        if self.perception is None:
            seed = int(sum(abs(v) for o in state["objects"].values() for v in o["position"]) * 1e4)
            self.perception = Perception(state, seed)
        basket = Perception.basket(state)
        if basket is None:
            raise RuntimeError("No basket in the scene; this agent handles pick-into-basket tasks")
        return self.perception.objects(state), basket

    async def _images(self, objects: list[SeenObject], highlight: str | None = None, crops: bool = False) -> list[tuple[str, bytes]]:
        images = []
        for camera in ("front", "top"):
            if camera not in self.context.cameras:
                continue
            jpeg = (await self.station.camera_jpeg(camera)).jpeg
            images.append((f"{camera} camera, objects ringed and labeled", mark(camera, jpeg, objects, highlight)))
            if crops and camera == "front":
                images.append(("close-ups from the front camera, labeled by id", crop_sheet(jpeg, objects)))
        return images

    # -- robot --------------------------------------------------------------

    async def _sequence(self, steps: list[dict]) -> str | None:
        self.result.tool_calls += 1
        call = RobotToolCall(f"search-{self.result.tool_calls}", "action_sequence", {"steps": steps})
        [result] = await self.robot.execute([call])
        problem = sequence_problem(result.text)
        self.context.log("sequence", steps=steps, problem=problem)
        return problem

    async def _arm(self) -> ArmState:
        return await self.station.arm(self.arm_name).state()

    async def _clear_trip(self) -> str | None:
        """Recover from an active trip (power cycle); returns what was cleared."""
        settle_until = time.monotonic() + TRIP_SETTLE_SECONDS
        state = await self._arm()
        while getattr(state, "active_trip", None) and time.monotonic() < settle_until:
            await asyncio.sleep(0.1)  # a trip clears by itself once the load is gone
            state = await self._arm()
        trip = getattr(state, "active_trip", None)
        if trip is None:
            return None
        outcome = await power_cycle(self.station, self.arm_name)
        self.result.recoveries += 1
        self.context.log("recover", outcome=outcome)
        return trip

    async def _back_off(self, point: tuple[float, float], orientation: dict) -> None:
        """Open the jaws and rise above `point`; fall back to the solver's orientation."""
        await self._sequence([{"gripper_opening": RELEASE_OPENING}])
        await self._clear_trip()
        up = [round(1000 * v, 1) for v in (*point, MIN_ABOVE_HEIGHT + 0.02)]
        problem = await self._sequence([{"movement": {"position_mm": up, "orientation": orientation, "max_joint_speed_degrees_per_second": SLOW_SPEED}}])
        if problem:
            await self._clear_trip()
            quaternion = await self._solver_quaternion((*point, MIN_ABOVE_HEIGHT + 0.03))
            if quaternion is not None:
                up[2] = round(1000 * (MIN_ABOVE_HEIGHT + 0.03), 1)
                await self._sequence([{"movement": {"position_mm": up, "orientation": {"quaternion": quaternion}, "max_joint_speed_degrees_per_second": SLOW_SPEED}}])

    async def _solver_quaternion(self, position: tuple[float, float, float]) -> list[float] | None:
        self.result.tool_calls += 1
        preview = await self.station.arm(self.arm_name).preview_pose(list(position))
        outcome = getattr(preview, "outcome", None)
        return list(outcome.pose.quaternion) if isinstance(outcome, ProjectedPoseOutcome) else None

    async def _reaches(self, position: tuple[float, float, float], tilt: float, jaw_yaw: float) -> str | None:
        """None if the pose is reachable exactly; otherwise the solver's reason."""
        orientation = GraspOrientation(approach=_approach(position[:2], tilt), jaw_yaw_degrees=jaw_yaw)
        self.result.tool_calls += 1
        preview = await self.station.arm(self.arm_name).preview_pose(list(position), orientation)
        outcome = getattr(preview, "outcome", None)
        if isinstance(outcome, ProjectedPoseOutcome) and outcome.within_tolerance:
            return None
        return str(getattr(outcome, "reason", None) or getattr(preview, "detail", None) or "not reachable")[:200]

    async def _reachable(self, candidate: Candidate) -> tuple[Waypoints | None, str | None]:
        """Approach and lift poses that reach, around the model's grasp pose; or why none do."""
        x, y, z = (v / 1000 for v in candidate.tool_point_mm)
        tilt, yaw = candidate.approach_tilt_degrees, candidate.jaw_yaw_degrees
        if problem := await self._reaches((x, y, z), tilt, yaw):
            return None, f"grasp pose: {problem}"
        aboves = sorted({h for h in (max(z + ABOVE_CLEARANCE, MIN_ABOVE_HEIGHT), *ABOVE_HEIGHTS) if h >= z + MIN_DESCENT}, reverse=True)
        above = None
        for height in aboves:
            if (problem := await self._reaches((x, y, height), tilt, yaw)) is None:
                above = height
                break
        if above is None:
            return None, f"no straight descent: every approach point from {1000 * aboves[0]:.0f} down to {1000 * aboves[-1]:.0f} mm is out of reach ({problem})"
        for height in LIFT_HEIGHTS:
            for extra in LIFT_EXTRA_TILTS:
                lift_tilt = min(MAX_TILT, tilt + extra)
                if (problem := await self._reaches((x, y, height), lift_tilt, yaw)) is None:
                    return Waypoints(above, height, lift_tilt), None
        return None, f"no lift: every lift pose from {1000 * LIFT_HEIGHTS[0]:.0f} down to {1000 * LIFT_HEIGHTS[-1]:.0f} mm is out of reach ({problem})"

    # -- the loop -------------------------------------------------------------

    async def run(self) -> AgentResult:
        try:
            await self._run()
        except ModelError as error:
            self.result.report = f"Stopped: {error}. " + self.result.report
        objects, basket = await self._see()
        moved = [o for o in objects if o.id in self._to_move]
        done = [o.id for o in moved if basket.contains(o.position)]
        self.result.claimed_success = bool(moved) and len(done) == len(moved)
        self.result.report = (
            f"Moved {len(done)} of {len(moved)} objects to the basket ({', '.join(done) or 'none'}); "
            f"{self.result.recoveries} trip recoveries. " + self.result.report
        )
        return self.result

    async def _run(self) -> None:
        objects, basket = await self._see()
        context = {"instruction": self.context.instruction, "objects": [o.describe() for o in objects], "basket": basket.describe()}
        text = (
            f"Task instruction: {self.context.instruction}\n\n"
            f"Objects found by perception (anonymous ids, millimeters, world frame): {json.dumps(context['objects'])}\n"
            f"Basket: {json.dumps(context['basket'])}\n\n"
            "Decide which objects the instruction says to move into the basket and which to leave where they are. "
            'Reply with JSON only: {"move": [ids], "keep": [ids], "why": "one sentence"}'
        )
        decision = await self._ask(SYSTEM_CLASSIFY, text, await self._images(objects, crops=True), ClassifyReply)
        known = {o.id for o in objects}
        self._to_move = [i for i in decision.move if i in known]
        self.context.log("classify", move=self._to_move, keep=decision.keep, why=decision.why)
        for object_id in self._to_move:
            await self._handle(object_id)

    async def _handle(self, object_id: str) -> None:
        for number in range(1, MAX_ATTEMPTS_PER_OBJECT + 1):
            objects, basket = await self._see()
            target = next(o for o in objects if o.id == object_id)
            if basket.contains(target.position):
                return
            others = [o for o in objects if o.id != object_id and not basket.contains(o.position)]
            choice = await self._choose(target, others, basket, number)
            if choice is None:
                continue
            chosen, waypoints = choice
            outcome, detail = await self._attempt(chosen, waypoints, target, basket)
            self.memory.attempts.setdefault(object_id, []).append(Attempt(number, chosen.model_dump(), outcome, detail))
            self.context.log("attempt", object=object_id, number=number, outcome=outcome, detail=detail)
            if outcome == "in_basket":
                return

    async def _choose(
        self, target: SeenObject, others: list[SeenObject], basket: Basket, number: int
    ) -> tuple[Candidate, Waypoints] | None:
        attempts = self.memory.attempts.get(target.id, [])
        text = (
            f"Pick up object {target.id}: {json.dumps(target.describe())} (height about {1000 * target.height:.0f} mm).\n"
            f"Other objects; do not touch them: {json.dumps([o.describe() for o in others])}\n"
            f"Basket: {json.dumps(basket.describe())}\n\n"
            f"Your earlier attempts on {target.id}, oldest first: {json.dumps(self.memory.for_object(target.id)) if attempts else 'none'}\n"
            f"Candidates the checks refused last round: {json.dumps(self.memory.rejected.get(target.id, [])) or 'none'}\n"
            f"Attempts on other objects this episode: {json.dumps(self.memory.lessons(target.id)) or 'none'}\n\n"
            f"Propose {K} different grasp candidates, best first. Do not repeat a failed attempt; change what its "
            "failure points to. Reply with JSON only: "
            '{"candidates": [{"tool_point_mm": [x, y, z], "approach_tilt_degrees": 0, "jaw_yaw_degrees": 0, '
            '"gripper_opening": 0.5, "why": "short reason"}]}'
        )
        reply = await self._ask(ROBOT_FACTS, text, await self._images([target, *others], highlight=target.id), CandidatesReply)
        rejected: list[str] = []
        for index, candidate in enumerate(reply.candidates[: K + 2]):
            problem = geometry_problem(candidate, target, others)
            if problem is None and (repeat := is_repeat(candidate, attempts)) is not None:
                problem = f"repeats failed attempt {repeat}"
            waypoints = None
            if problem is None:
                waypoints, problem = await self._reachable(candidate)
            self.context.log(
                "check", object=target.id, round=number, index=index, candidate=candidate.model_dump(),
                problem=problem, waypoints=asdict(waypoints) if waypoints else None,
            )  # fmt: skip
            if waypoints is not None:
                self.memory.rejected[target.id] = rejected
                return candidate, waypoints
            rejected.append(f"{candidate.model_dump(exclude={'why'})}: {problem}")
        self.memory.rejected[target.id] = rejected
        self.memory.attempts.setdefault(target.id, []).append(
            Attempt(number, reply.candidates[0].model_dump(), "no_feasible_candidate", "; ".join(rejected)[:1500])
        )
        return None

    async def _attempt(self, candidate: Candidate, waypoints: Waypoints, target: SeenObject, basket: Basket) -> tuple[str, str]:
        x, y, z = (v / 1000 for v in candidate.tool_point_mm)
        orientation = {"approach": _approach((x, y), candidate.approach_tilt_degrees), "jaw_yaw_degrees": candidate.jaw_yaw_degrees}

        def move(height: float, speed: float, tilt: float = candidate.approach_tilt_degrees) -> dict:
            position = [round(1000 * v, 1) for v in (x, y, height)]
            pose = {"approach": _approach((x, y), tilt), "jaw_yaw_degrees": candidate.jaw_yaw_degrees}
            return {"position_mm": position, "orientation": pose, "max_joint_speed_degrees_per_second": speed}

        problem = await self._sequence(
            [
                {"movement": move(waypoints.above, MOVE_SPEED), "gripper_opening": candidate.gripper_opening},
                {"movement": move(z, SLOW_SPEED)},
                {"gripper_opening": 0.0},
            ]
        )
        if problem:
            trip = await self._clear_trip()
            await self._back_off((x, y), orientation)
            return ("tripped" if trip else "motion_failed"), f"approach or grasp: {problem}"
        opening = (await self._arm()).gripper_opening or 0.0
        problem = await self._sequence([{"movement": move(waypoints.lift, SLOW_SPEED, waypoints.lift_tilt_degrees)}])
        if problem:
            await self._clear_trip()
            await self._back_off((x, y), orientation)
            return "lift_failed", f"lift: {problem}; jaws stopped at opening {opening:.2f}"
        objects, _ = await self._see()
        now = next(o for o in objects if o.id == target.id)
        if now.position[2] < LIFTED_HEIGHT:
            shift = 1000 * math.dist(now.position[:2], target.position[:2])
            await self._back_off((x, y), orientation)
            if opening <= CLOSED_EMPTY:
                return "missed", f"the jaws closed fully on nothing; the object moved {shift:.0f} mm"
            return "slipped", f"the jaws closed on it (opening {opening:.2f}) but it stayed on the table; moved {shift:.0f} mm"
        return await self._deliver(target, basket, (x, y), orientation, opening)

    async def _deliver(self, target: SeenObject, basket: Basket, grasp: tuple[float, float], orientation: dict, opening: float) -> tuple[str, str]:
        bx, by = basket.center
        carry = await self._solver_quaternion((bx, by, CARRY_HEIGHT))
        drop = await self._solver_quaternion((bx, by, DROP_HEIGHT))
        if carry is None or drop is None:
            await self._back_off(grasp, orientation)
            return "basket_unreachable", "no reachable pose over the basket"

        def over(height: float, quaternion: list[float], speed: float) -> dict:
            return {"position_mm": [round(1000 * v, 1) for v in (bx, by, height)], "orientation": {"quaternion": quaternion}, "max_joint_speed_degrees_per_second": speed}

        problem = await self._sequence(
            [
                {"movement": over(CARRY_HEIGHT, carry, MOVE_SPEED)},
                {"movement": over(DROP_HEIGHT, drop, SLOW_SPEED)},
                {"gripper_opening": RELEASE_OPENING},
                {"movement": over(CARRY_HEIGHT, carry, SLOW_SPEED)},
            ]
        )
        if problem:
            await self._clear_trip()
            await self._sequence([{"gripper_opening": RELEASE_OPENING}])
        objects, _ = await self._see()
        now = next(o for o in objects if o.id == target.id)
        if basket.contains(now.position):
            return "in_basket", f"grasped at opening {opening:.2f} and released into the basket"
        where = [round(1000 * v) for v in now.position]
        return "dropped_outside", f"lifted, but it ended at {where} mm, outside the basket" + (f"; carry: {problem}" if problem else "")
