"""BRAIN SEAT. Every model call lives in this file.

The rest of the code only uses four things:
    brain.plan(job, scene, lessons, target) -> steps
    brain.explain(result)                   -> [lesson text]
    brain.revise(message, position, steps)  -> steps
    brain.follow_up(message)                -> {"target": "start" | "goal"}
A step is {"do": "push", "to": [x, y]} or {"do": "clear", "what": name}.
brain.calls counts model calls, so the panel can show thinking against remembering.
"""
import math


class FakeBrain:
    """Rules standing in for Gemini, so the loop, the panel and the tests run with no key."""

    name = "rules"  # not a model. The panel shows this label, so nobody mistakes it for Gemini.

    def __init__(self):
        self.calls = 0

    def plan(self, job, scene, lessons, target):
        self.calls += 1
        notes = " ".join(lessons).lower()
        pos = scene["watch"]
        steps, detours = [], []
        for o in scene["obstacles"]:
            if f"go round the {o['name']}" in notes:
                y = o["y"] + o["r"] + 40.0
                detours += [[o["x"] - o["r"] - 30.0, y], [o["x"] + o["r"] + 30.0, y]]
            elif f"clear the {o['name']}" in notes:
                steps.append({"do": "clear", "what": o["name"]})
        detours.sort(key=lambda p: math.hypot(p[0] - pos[0], p[1] - pos[1]))
        steps += [{"do": "push", "to": p} for p in detours]
        steps.append({"do": "push", "to": list(target)})
        return steps

    def explain(self, result):
        self.calls += 1
        lessons = []
        for name in result.get("too_heavy", []):
            lessons.append(f"The {name} is too heavy to push. Go round the {name}.")
        for name in result["touched"]:
            if name == result.get("blocked_by"):
                lessons.append(f"The {name} does not move. Go round the {name}.")
            else:
                lessons.append(f"Clear the {name} first.")
        return lessons

    def revise(self, message, position, steps):
        self.calls += 1
        m = message.lower()
        dy = 70.0 if "left" in m else -70.0 if "right" in m else 0.0
        if not dy:
            return steps
        return [{"do": "push", "to": [position[0], position[1] + dy]}] + steps

    def follow_up(self, message):
        self.calls += 1
        return {"target": "start" if "back" in message.lower() else "goal"}


class GeminiBrain:
    """Gemini 4. NOT WRITTEN YET. Brain seat fills this in.

    Start from RUA's own example, examples/python/agent_quickstart.py with --provider gemini,
    and the adapter hebbian_rua.client.llm.gemini. We have not run either.
    Ask for JSON back in the step format above. Keep frames small.
    plan:      job + scene (+ frame) + lessons -> steps. Decide what can be pushed aside.
    explain:   the run result (+ before and after frames) -> one-line lessons.
    revise:    a spoken or typed message + where the arm is + remaining steps -> new steps.
    follow_up: the message + the last job -> where the watch should go.
    """

    name = "gemini"

    def __init__(self):
        self.calls = 0

    def plan(self, job, scene, lessons, target):
        raise NotImplementedError("Brain seat")

    def explain(self, result):
        raise NotImplementedError("Brain seat")

    def revise(self, message, position, steps):
        raise NotImplementedError("Brain seat")

    def follow_up(self, message):
        raise NotImplementedError("Brain seat")
