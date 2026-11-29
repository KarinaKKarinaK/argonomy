"""Run with:  python3 tests/test_argonomy.py     No keys, no arm, no network."""
import math
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from argonomy.brain import FakeBrain
from argonomy.events import Events
from argonomy.eyes import FakeEyes
from argonomy.loop import Memory, Session
from argonomy.robot import FakeRobot, demo_world

JOB = "Get the watch to the corner"


def make(path, delay=0.0):
    world = demo_world()
    eyes = FakeEyes(world)
    session = Session(FakeRobot(world, delay), eyes, FakeBrain(), Memory(path), Events())
    return world, eyes, session


def main():
    path = Path(tempfile.mkdtemp()) / "memory.json"
    world, eyes, s = make(path)

    # 1. First attempt: clips the cup, blocked by the bottle.
    r1 = s.run(JOB)
    assert r1["status"] == "failed" and r1["touches"] == 2, r1
    assert len(s.memory.lessons()) == 2, s.memory.lessons()

    # 2. With the lessons: clean, and the route is saved.
    world.reset()
    r2 = s.run(JOB)
    assert r2["status"] == "done" and r2["touches"] == 0, r2
    assert s.memory.data["route"], "route not saved"

    # 3. From memory: the saved route runs with no planning call.
    world.reset()
    r3 = s.run(JOB)
    assert r3["status"] == "done" and r3["model_calls"] < r2["model_calls"], (r2, r3)

    # 4. Memory off: bad again.
    world.reset()
    r4 = s.run(JOB, use_memory=False)
    assert r4["touches"] == 2, r4

    # 5. Restart: a new session reads the same file, and does it blind.
    world, eyes, s = make(path)
    eyes.blind = True
    r5 = s.run(JOB)
    assert r5["status"] == "done" and r5["touches"] == 0 and r5["blind"], r5
    eyes.blind = False

    # 6. Follow-up: the session is still open and knows where "back" is.
    r6 = s.say("now put it back")
    assert r6["status"] == "done", r6
    assert math.hypot(world.watch[0] - 100, world.watch[1]) < 20, world.watch

    # 7. Steering: a message in mid-move changes the plan, and the run still finishes.
    path2 = Path(tempfile.mkdtemp()) / "memory.json"
    world, eyes, s = make(path2, delay=0.002)
    s.memory.learn(["Clear the cup first.", "Go round the bottle."], "seed", by="operator")
    out = {}
    t = threading.Thread(target=lambda: out.update(s.run(JOB)))
    t.start()
    while not s.active:
        pass
    s.say("guard on your right, go left")
    t.join(10)
    assert out["status"] == "done", out
    assert any(e["stage"] == "steer" for e in s.events.log), "no steering happened"

    # 8. Stop: the arm stops and the watch is not at the goal.
    world.reset()
    t = threading.Thread(target=lambda: out.update(s.run(JOB)))
    t.start()
    while not s.active:
        pass
    s.say("stop")
    t.join(10)
    assert out["status"] == "stopped", out

    # 9. A lesson switched off stops being used.
    s.memory.toggle(0, False)
    assert len(s.memory.lessons()) == 1

    print("PASS: 9 checks")


if __name__ == "__main__":
    main()
