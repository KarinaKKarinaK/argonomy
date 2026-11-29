"""ARM SEAT. Everything that touches the arm lives in this file.

The rest of the code only uses four things:
    robot.push_to([x, y])  -> {"status": "done" | "blocked" | "interrupted", "by": name or None}
    robot.clear(name)      -> {"status": "done" | "too_heavy" | "unknown"}
    robot.stop()
    robot.position()       -> [x, y]
Units are millimetres on the table. FakeRobot lets everyone else work with no arm.
"""
import math
import time
from dataclasses import dataclass, field


@dataclass
class Obstacle:
    name: str
    x: float
    y: float
    r: float
    movable: bool


@dataclass
class World:
    """The fake table. The watch is pushed by the arm, so its position is the arm's."""
    watch: list
    goal: list
    obstacles: list
    touched: set = field(default_factory=set)

    def __post_init__(self):
        self._start = (list(self.watch), [(o.x, o.y) for o in self.obstacles])

    def reset(self):
        """The judge sets the course up again."""
        self.watch = list(self._start[0])
        for o, (x, y) in zip(self.obstacles, self._start[1]):
            o.x, o.y = x, y
        self.touched = set()


def demo_world():
    return World(
        watch=[100.0, 0.0],
        goal=[300.0, 0.0],
        obstacles=[
            Obstacle("cup", 150.0, 0.0, 20.0, movable=True),
            Obstacle("bottle", 230.0, 0.0, 25.0, movable=False),
        ],
    )


class FakeRobot:
    name = "fake arm"

    def __init__(self, world, step_delay=0.0):
        self.world = world
        self.step_delay = step_delay  # seconds per 5 mm, so the panel has something to show
        self.interrupt = lambda: False  # the loop sets this: True means a message is waiting

    def position(self):
        return list(self.world.watch)

    def stop(self):
        pass  # the fake arm stops as soon as push_to returns

    def push_to(self, target):
        w = self.world
        while True:
            dx, dy = target[0] - w.watch[0], target[1] - w.watch[1]
            dist = math.hypot(dx, dy)
            if dist < 1.0:
                return {"status": "done", "by": None}
            if self.interrupt():
                return {"status": "interrupted", "by": None}
            step = min(5.0, dist)
            nx, ny = w.watch[0] + dx / dist * step, w.watch[1] + dy / dist * step
            for o in w.obstacles:
                if math.hypot(nx - o.x, ny - o.y) < o.r:
                    w.touched.add(o.name)
                    if not o.movable:
                        return {"status": "blocked", "by": o.name}
            w.watch = [nx, ny]
            if self.step_delay:
                time.sleep(self.step_delay)

    def clear(self, name):
        for o in self.world.obstacles:
            if o.name == name:
                if not o.movable:
                    return {"status": "too_heavy"}
                o.y -= 120.0  # shoved out of the way
                return {"status": "done"}
        return {"status": "unknown"}


class RuaRobot:
    """The real arm through Hebbian RUA. NOT WRITTEN YET. Arm seat fills this in.

    Calls named in the RUA docs (docs/write-your-own-loop.md, docs/control-model.md).
    We have not run them. Check each one on the arm before trusting it.
      - StationClient(), station.holding_lease("argonomy") -> lease
      - lease.arm("arm").move_to_pose(position_metres([x, y, z], unit="mm"), orientation)
      - station.arm("arm").stop()                      needs no lease
      - (await station.arm("arm").state()).tool.position
      - result.completed / outcome "stopped_short" may mean the pusher hit something
    push_to: go above the watch, lower to push height, move to the target, lift.
    Table mm to arm mm needs the four-corner mapping (Arm seat owns it).
    """

    name = "rua"

    def __init__(self):
        self.interrupt = lambda: False

    def position(self):
        raise NotImplementedError("Arm seat: read the tool position from the station")

    def stop(self):
        raise NotImplementedError("Arm seat: station.arm('arm').stop()")

    def push_to(self, target):
        raise NotImplementedError("Arm seat: see the class docstring")

    def clear(self, name):
        raise NotImplementedError("Arm seat: push the named thing sideways off the route")
