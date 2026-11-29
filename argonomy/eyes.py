"""EYES SEAT. The camera, and the score after each run.

The rest of the code only uses two things:
    eyes.look()                 -> scene dict, or None when the camera is covered
    eyes.judge(target, started) -> {"touches": int, "touched": [names], "done": bool, "seconds": float}
A scene is {"watch": [x, y], "goal": [x, y], "obstacles": [{"name", "x", "y", "r"}]}, in table mm.
The scene does not say what is movable. The brain has to work that out.
"""
import math
import time


class FakeEyes:
    def __init__(self, world):
        self.world = world
        self.blind = False  # True is the tissue over the lens

    def look(self):
        if self.blind:
            return None
        w = self.world
        return {
            "watch": list(w.watch),
            "goal": list(w.goal),
            "obstacles": [{"name": o.name, "x": o.x, "y": o.y, "r": o.r} for o in w.obstacles],
        }

    def judge(self, target, started):
        w = self.world
        return {
            "touches": len(w.touched),
            "touched": sorted(w.touched),
            "done": math.hypot(w.watch[0] - target[0], w.watch[1] - target[1]) < 20.0,
            "seconds": round(time.time() - started, 1),
        }


class CameraEyes:
    """The real camera. NOT WRITTEN YET. Eyes seat fills this in.

    look():  grab a frame (RUA: station.camera_jpeg(name), unverified), ask Gemini to point at
             the watch and each obstruction, turn pixels into table mm with the four-corner mapping.
             Return None if the frame is too dark or blurred (the blindfold).
    judge(): count touches. Simplest: an obstruction that moved between the before and after
             frames was touched. Time comes from the clock.
    """

    def look(self):
        raise NotImplementedError("Eyes seat")

    def judge(self, target, started):
        raise NotImplementedError("Eyes seat")
