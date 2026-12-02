"""Start Argonomy.   python3 run.py           fake robot, fake brain, panel on http://127.0.0.1:8800
                      python3 run.py --real     the arm, the camera and Gemini (once those seats are written)
                      python3 run.py --brain real   one real part, the rest fake
"""
import argparse

from argonomy.brain import FakeBrain, GeminiBrain
from argonomy.events import Events
from argonomy.eyes import CameraEyes, FakeEyes
from argonomy.loop import Memory, Session
from argonomy.robot import FakeRobot, RuaRobot, demo_world
from argonomy.server import serve

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", action="store_true", help="arm, camera and Gemini all real")
    ap.add_argument("--robot", choices=["fake", "real"], help="override one part, to test a seat alone")
    ap.add_argument("--eyes", choices=["fake", "real"])
    ap.add_argument("--brain", choices=["fake", "real"])
    ap.add_argument("--port", type=int, default=8800)
    ap.add_argument("--memory", default="outputs/memory.json")
    args = ap.parse_args()
    use = {k: (getattr(args, k) or ("real" if args.real else "fake")) == "real" for k in ("robot", "eyes", "brain")}

    # The fake table backs whichever parts are fake.
    world = demo_world() if not (use["robot"] and use["eyes"]) else None
    robot = RuaRobot() if use["robot"] else FakeRobot(world, step_delay=0.05)
    eyes = CameraEyes() if use["eyes"] else FakeEyes(world)
    brain = GeminiBrain() if use["brain"] else FakeBrain()
    session = Session(robot, eyes, brain, Memory(args.memory), Events("outputs/events.jsonl"))
    server = serve(session, world, args.port)
    print(f"Argonomy panel: http://127.0.0.1:{args.port}  real parts: {[k for k, v in use.items() if v] or 'none'}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
