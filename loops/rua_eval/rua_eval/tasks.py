"""Benchmark tasks: a seeded scene, an instruction, and a physics-based score.

Scores read the simulator's true state, never the agent's report, so an agent
that claims success without achieving it is caught. Positions are meters in the
robot's world frame (+X forward, +Y left, +Z up); instructions use millimeters,
as RUA's model-facing tools do.
"""

import math
import random
from dataclasses import dataclass, field
from typing import ClassVar

CUBE_HALF = 0.0125
COLORS = {"red": "red_cube", "green": "green_cube", "blue": "blue_cube"}
# Comfortably reachable table area in front of the arm.
REACH_X = (0.17, 0.25)
REACH_Y = (-0.10, 0.10)
MIN_SPACING = 0.06
ZONE_HALF = 0.03
INK_HEIGHT_MM = 20
NUT_HALF_HEIGHT = 0.0065  # so101_sim/world.py: an M16 nut, 24 mm across flats
NUT_SPACING = 0.045
NUT_REACH_X = (0.17, 0.25)  # nearer the base, the gripper body touches the table at grasp height
NUT_REACH_Y = (-0.11, 0.11)
# so101_sim/world.py's hook: handle half-length and the crossbar's center in the
# hook frame (the handle's center). The crossbar spans y -76..+12 mm in that frame.
HOOK_HANDLE_HALF_LENGTH = 0.16
HOOK_BAR_CENTER = (0.166, -0.032)
HOOK_BAR_HALF_THICKNESS = 0.006


@dataclass(frozen=True)
class Setup:
    scene: dict  # for SimControl.arrange
    instruction: str  # all the agent is told
    target: dict = field(default_factory=dict)  # privileged details for scoring and baselines


@dataclass(frozen=True)
class Score:
    success: bool
    metric: float  # task-specific error in millimeters; lower is better
    detail: str


class Task:
    name: str
    difficulty: str
    description: str

    def setup(self, seed: int) -> Setup:
        raise NotImplementedError

    def score(self, setup: Setup, state: dict) -> Score:
        raise NotImplementedError


def _spread_points(rng: random.Random, count: int) -> list[tuple[float, float]]:
    """Seeded positions in the reach area, at least MIN_SPACING apart."""
    for _ in range(1000):
        points = [(rng.uniform(*REACH_X), rng.uniform(*REACH_Y)) for _ in range(count)]
        if all(
            math.dist(a, b) >= MIN_SPACING for i, a in enumerate(points) for b in points[i + 1 :]
        ):
            return [(round(x, 4), round(y, 4)) for x, y in points]
    raise RuntimeError("Could not place objects; the reach area is too small")


def _scatter_nuts(rng: random.Random, count: int) -> list[tuple[float, float]]:
    """Seeded nut positions, placed one at a time at least NUT_SPACING apart."""
    points: list[tuple[float, float]] = []
    for _ in range(10000):
        point = (round(rng.uniform(*NUT_REACH_X), 4), round(rng.uniform(*NUT_REACH_Y), 4))
        if all(math.dist(point, other) >= NUT_SPACING for other in points):
            points.append(point)
            if len(points) == count:
                return points
    raise RuntimeError("Could not place the nuts; the reach area is too small")


def _mm(point: tuple[float, ...] | list[float]) -> str:
    return ", ".join(f"{1000 * v:.0f}" for v in point)


class Touch(Task):
    name = "touch"
    difficulty = "easy"
    description = "Find a colored cube among distractors and hover the tool just above it."

    def setup(self, seed: int) -> Setup:
        rng = random.Random(seed)
        positions = _spread_points(rng, 3)
        colors = list(COLORS)
        rng.shuffle(colors)
        target = colors[0]
        return Setup(
            scene={"objects": {COLORS[c]: list(p) for c, p in zip(colors, positions, strict=True)}},
            instruction=(
                f"Move the gripper so the tool point hovers 1 to 3 cm directly above the "
                f"{target} cube, hold it there, then finish."
            ),
            target={"cube": COLORS[target]},
        )

    def score(self, setup: Setup, state: dict) -> Score:
        cube = state["objects"][setup.target["cube"]]["position"]
        tool = state["tool_point"]
        horizontal = math.dist(tool[:2], cube[:2])
        height = tool[2] - (cube[2] + CUBE_HALF)
        success = horizontal < 0.015 and 0.005 < height < 0.035
        return Score(
            success,
            1000 * horizontal,
            f"tool {1000 * horizontal:.0f} mm off-center, {1000 * height:.0f} mm above the cube",
        )


class Push(Task):
    name = "push"
    difficulty = "medium"
    description = "Move a cube into a target zone, by pushing or by picking it up."

    def setup(self, seed: int) -> Setup:
        rng = random.Random(seed)
        cube_at, zone_at = _spread_points(rng, 2)
        color = rng.choice(list(COLORS))
        return Setup(
            scene={
                "objects": {COLORS[color]: list(cube_at)},
                "zone": {"center": list(zone_at), "half_size": ZONE_HALF},
            },
            instruction=(
                f"Move the {color} cube into the pink square on the table, by pushing it "
                f"with the gripper or by picking it up. The cube must end inside the square. "
                f"Then finish."
            ),
            target={"cube": COLORS[color], "zone": list(zone_at)},
        )

    def score(self, setup: Setup, state: dict) -> Score:
        cube = state["objects"][setup.target["cube"]]["position"]
        zone = setup.target["zone"]
        dx, dy = abs(cube[0] - zone[0]), abs(cube[1] - zone[1])
        on_table = cube[2] < CUBE_HALF + 0.01
        success = on_table and dx < ZONE_HALF and dy < ZONE_HALF
        distance = math.dist(cube[:2], zone)
        return Score(success, 1000 * distance, f"cube {1000 * distance:.0f} mm from the zone center")


def _outline(shape: str, center: tuple[float, float], size: float) -> list[tuple[float, float]]:
    """Closed outline points of a shape `size` meters across, starting at its first corner."""
    cx, cy = center
    if shape == "circle":
        return [
            (cx + size / 2 * math.cos(t), cy + size / 2 * math.sin(t))
            for t in (2 * math.pi * i / 48 for i in range(49))
        ]
    if shape == "square":
        h = size / 2
        corners = [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]
    else:  # triangle, pointing away from the robot
        r = size / math.sqrt(3)
        corners = [
            (cx + r * math.cos(a), cy + r * math.sin(a))
            for a in (0.0, 2 * math.pi / 3, 4 * math.pi / 3)
        ]
    corners.append(corners[0])
    points = []
    for (x0, y0), (x1, y1) in zip(corners, corners[1:], strict=False):
        points += [(x0 + (x1 - x0) * k / 12, y0 + (y1 - y0) * k / 12) for k in range(12)]
    return [*points, corners[0]]


class Draw(Task):
    name = "draw"
    difficulty = "medium"
    description = "Draw a shape on paper with a virtual marker: a precise continuous path."
    SIZE = 0.06
    PAPER_CENTER = (0.20, 0.0)
    PAPER_HALF = (0.06, 0.08)

    def setup(self, seed: int) -> Setup:
        rng = random.Random(seed)
        shape = rng.choice(["square", "circle", "triangle"])
        center = (
            round(self.PAPER_CENTER[0] + rng.uniform(-0.01, 0.01), 3),
            round(self.PAPER_CENTER[1] + rng.uniform(-0.015, 0.015), 3),
        )
        return Setup(
            scene={
                "paper": {"center": list(self.PAPER_CENTER), "half_size": list(self.PAPER_HALF)},
                "marker": True,
            },
            instruction=(
                f"A marker is attached to the gripper: the tool point leaves ink on the white "
                f"paper whenever it is below {INK_HEIGHT_MM} mm height (it cannot go much below "
                f"10 mm without touching the table). Draw a {shape} "
                f"{1000 * self.SIZE:.0f} mm across, centered at x, y = ({_mm(center)}) mm, as one "
                f"closed outline. Keep the marker above {INK_HEIGHT_MM} mm when not drawing. "
                f"Then finish."
            ),
            target={"shape": shape, "center": list(center), "size": self.SIZE},
        )

    def score(self, setup: Setup, state: dict) -> Score:
        ink = [tuple(p) for p in state["ink"]]
        outline = _outline(setup.target["shape"], tuple(setup.target["center"]), setup.target["size"])
        if len(ink) < 10:
            return Score(False, float("inf"), f"only {len(ink)} ink points")
        precision = sum(min(math.dist(p, q) for q in outline) for p in ink) / len(ink)
        coverage = sum(min(math.dist(q, p) for p in ink) < 0.006 for q in outline) / len(outline)
        success = precision < 0.005 and coverage > 0.8
        return Score(
            success,
            1000 * precision,
            f"ink {1000 * precision:.1f} mm from the outline on average, covers {100 * coverage:.0f}%",
        )


class Stack(Task):
    name = "stack"
    difficulty = "hard"
    description = "Pick up one cube and place it on another: a real grasp."

    def setup(self, seed: int) -> Setup:
        rng = random.Random(seed)
        top, base = rng.sample(list(COLORS), 2)
        top_at, base_at = _spread_points(rng, 2)
        return Setup(
            scene={"objects": {COLORS[top]: list(top_at), COLORS[base]: list(base_at)}},
            instruction=f"Pick up the {top} cube and place it on top of the {base} cube. Then finish.",
            target={"top": COLORS[top], "base": COLORS[base]},
        )

    def score(self, setup: Setup, state: dict) -> Score:
        top = state["objects"][setup.target["top"]]["position"]
        base = state["objects"][setup.target["base"]]["position"]
        horizontal = math.dist(top[:2], base[:2])
        stacked = abs(top[2] - (base[2] + 2 * CUBE_HALF)) < 0.006
        success = stacked and horizontal < 0.012 and base[2] < CUBE_HALF + 0.005
        return Score(
            success,
            1000 * horizontal,
            f"top cube {1000 * horizontal:.0f} mm off-center, {1000 * (top[2] - base[2]):.0f} mm above the base",
        )


class Sort(Task):
    """A real SO-101 demo rebuilt in simulation: one instruction, no demos, no task code.

    Black nuts are faulty and go in the basket beside the arm; steel nuts stay
    put. The instruction gives no coordinates, as in the demo, so the agent has to
    find the nuts and the basket in the camera images.
    """

    name = "sort"
    difficulty = "hard"
    description = "Remove the faulty (black) nuts into the basket and leave the steel ones: repeated grasps."
    BASKET_CENTER = (0.12, 0.20)  # beside the arm, on the side away from the start pose
    MAT: ClassVar[dict] = {"center": [0.21, 0.0], "half_size": [0.07, 0.13]}  # a wood work mat under the nuts
    GOOD_NUT_TOLERANCE = 0.03  # a steel nut may be nudged this far and still count as left alone

    def setup(self, seed: int) -> Setup:
        rng = random.Random(seed)
        faulty_count, good_count = rng.randint(1, 3), rng.randint(2, 3)
        positions = _scatter_nuts(rng, faulty_count + good_count)
        faulty = [f"black_nut_{i}" for i in range(faulty_count)]
        good = [f"steel_nut_{i}" for i in range(good_count)]
        objects = {
            name: [*point, round(rng.uniform(0, 60), 1)]
            for name, point in zip(faulty + good, positions, strict=True)
        }
        return Setup(
            scene={"objects": objects, "basket": {"center": list(self.BASKET_CENTER)}, "mat": self.MAT},
            instruction=(
                "The black nuts on the table are faulty. Remove them into the basket beside you. "
                "Leave the steel nuts where they are. Then finish."
            ),
            target={
                "faulty": faulty,
                "good": {name: objects[name][:2] for name in good},
                "basket": list(self.BASKET_CENTER),
            },
        )

    def score(self, setup: Setup, state: dict) -> Score:
        basket = state["basket"]
        (cx, cy), (hx, hy) = basket["center"], basket["inner_half_size"]

        def in_basket(name: str) -> bool:
            x, y, z = state["objects"][name]["position"]
            return abs(x - cx) < hx and abs(y - cy) < hy and z < basket["wall_height"]

        faulty = setup.target["faulty"]
        removed = sum(in_basket(name) for name in faulty)
        good = setup.target["good"]
        binned_good = sum(in_basket(name) for name in good)
        moved_good = max(
            math.dist(state["objects"][name]["position"][:2], start) for name, start in good.items()
        )
        success = removed == len(faulty) and binned_good == 0 and moved_good < self.GOOD_NUT_TOLERANCE
        distance = sum(
            math.dist(state["objects"][name]["position"][:2], (cx, cy)) for name in faulty
        ) / len(faulty)
        return Score(
            success,
            1000 * distance,
            f"{removed}/{len(faulty)} faulty nuts in the basket, {binned_good} steel nuts in it, "
            f"steel nuts moved up to {1000 * moved_good:.0f} mm",
        )


class Retrieve(Task):
    """Idea A: an object out of reach, and a tool that can bring it back.

    The cube sits a few centimeters past the farthest point the tool point can
    reach at table height (about 465 mm from the base), so neither a grasp nor a
    push can move it toward the arm. The hook lies beside it with its crossbar
    just behind the cube and its handle's near end inside the reach of a grasp
    from straight above (300 mm). Dragging the hook back brings the cube into the
    pink square. The instruction names neither the hook nor the reach limit.
    """

    name = "retrieve"
    difficulty = "hard"
    description = "Bring an out-of-reach cube into a square within reach: needs the hook as a tool."
    CUBE_X = (0.52, 0.54)
    CUBE_Y = (-0.04, 0.04)
    HANDLE_OFFSET_Y = 0.045  # the handle's center beside the cube's, clear of it
    BAR_GAP = 0.003  # between the cube's far face and the crossbar
    ZONE_X = 0.40
    ZONE_HALF = 0.04

    def setup(self, seed: int) -> Setup:
        rng = random.Random(seed)
        color = rng.choice(list(COLORS))
        cube = (round(rng.uniform(*self.CUBE_X), 4), round(rng.uniform(*self.CUBE_Y), 4))
        bar_x = cube[0] + CUBE_HALF + self.BAR_GAP + HOOK_BAR_HALF_THICKNESS
        hook = (round(bar_x - HOOK_BAR_CENTER[0], 4), round(cube[1] + self.HANDLE_OFFSET_Y, 4))
        zone = (self.ZONE_X, cube[1])
        return Setup(
            scene={
                "objects": {COLORS[color]: list(cube), "hook": [*hook, 0.0]},
                "zone": {"center": list(zone), "half_size": self.ZONE_HALF},
            },
            instruction=(
                f"Bring the {color} cube into the pink square on the table. You may use "
                f"anything on the table. The cube must end inside the square. Then finish."
            ),
            target={"cube": COLORS[color], "zone": list(zone), "start": list(cube)},
        )

    def score(self, setup: Setup, state: dict) -> Score:
        cube = state["objects"][setup.target["cube"]]["position"]
        zone = setup.target["zone"]
        inside = abs(cube[0] - zone[0]) < self.ZONE_HALF and abs(cube[1] - zone[1]) < self.ZONE_HALF
        success = inside and cube[2] < CUBE_HALF + 0.01
        moved = setup.target["start"][0] - cube[0]
        distance = math.dist(cube[:2], zone)
        return Score(
            success,
            1000 * distance,
            f"cube {1000 * distance:.0f} mm from the zone center, pulled {1000 * moved:.0f} mm in, "
            f"{1000 * math.hypot(*cube[:2]):.0f} mm from the base",
        )


TASKS: dict[str, Task] = {
    task.name: task for task in (Touch(), Push(), Draw(), Stack(), Sort(), Retrieve())
}
