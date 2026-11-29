"""LOOP SEAT. Recall, act (and listen), judge, learn. Plus memory on disk."""
import json
import queue
import time
from pathlib import Path

STOP_WORDS = ("stop", "freeze", "halt")


class Memory:
    """What survives a restart: lessons, the saved route, the record of runs."""

    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            self.data = json.loads(self.path.read_text())
        else:
            self.data = {"job": "", "version": 0, "lessons": [], "route": None, "record": []}

    def lessons(self):
        return [l["text"] for l in self.data["lessons"] if l["on"]]

    def learn(self, texts, run_id, by="reviewer"):
        known = {l["text"] for l in self.data["lessons"]}
        new = [t for t in texts if t not in known]
        for t in new:
            self.data["lessons"].append({"text": t, "from": run_id, "by": by, "on": True})
        if new:
            self.data["version"] += 1
            self.data["route"] = None  # a new lesson means the old route is out of date
        return new

    def toggle(self, index, on):
        self.data["lessons"][index]["on"] = bool(on)
        self.data["route"] = None
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2))


class Session:
    """One open conversation with the robot. It stays open between jobs."""

    def __init__(self, robot, eyes, brain, memory, events):
        self.robot, self.eyes, self.brain, self.memory, self.events = robot, eyes, brain, memory, events
        self.inbox = queue.Queue()
        self.active = False
        self.runs = len(memory.data["record"])
        self.start = memory.data.get("start")  # where the watch was before the first job
        self.goal = memory.data.get("goal")    # kept on disk so a blind run after a restart knows them
        self.last_job = ""
        robot.interrupt = lambda: not self.inbox.empty()

    def say(self, text):
        """A message during a run steers it. A message between runs is a follow-up."""
        self.events.emit("say", text)
        if self.active:
            self.inbox.put(text)
            return None
        where = self.brain.follow_up(text)["target"]
        target = self.start if where == "start" and self.start else self.goal
        return self.run(text, target=target, follow_up=True)

    def run(self, job, use_memory=True, target=None, follow_up=False):
        ev, mem = self.events, self.memory
        self.runs += 1
        run_id = f"run-{self.runs:03d}"
        calls_before = self.brain.calls
        started = time.time()
        self.active = True
        while not self.inbox.empty():  # ponytail: messages sent before the run are dropped
            self.inbox.get()
        try:
            ev.emit("job", job, run=run_id, memory=use_memory)

            # Recall
            lessons = mem.lessons() if use_memory else []
            route = mem.data["route"] if use_memory and not follow_up else None
            ev.emit("recall", f"{len(lessons)} lessons, " + ("saved route" if route else "no saved route"))

            # Plan, or run the saved route
            scene = self.eyes.look()
            if scene:
                self.start = self.start or list(scene["watch"])
                self.goal = self.goal or list(scene["goal"])
            target = list(target or self.goal or [])
            if route:
                steps = [dict(s) for s in route]
                ev.emit("plan", f"Running the saved route, {len(steps)} steps", by="memory")
            elif scene is None:
                ev.emit("proof", "I cannot see and I have no saved route for this.", status="failed")
                return {"run": run_id, "status": "failed", "touches": 0, "touched": [], "seconds": 0.0}
            else:
                steps = self.brain.plan(job, scene, lessons, target)
                ev.emit("plan", f"Planned {len(steps)} steps", by=self.brain.name, steps=steps)

            # Act, and listen while acting
            status, blocked_by, too_heavy, done_steps, i = "done", None, [], [], 0
            while i < len(steps):
                if not self.inbox.empty():
                    msg = self.inbox.get()
                    self.robot.stop()
                    if any(w in msg.lower() for w in STOP_WORDS):
                        status = "stopped"
                        ev.emit("steer", "Stopped.", by="code")
                        break
                    steps = steps[:i] + self.brain.revise(msg, self.robot.position(), steps[i:])
                    ev.emit("steer", f"Changed plan after: {msg}", by=self.brain.name, steps=steps[i:])
                    continue
                step = steps[i]
                if step["do"] == "clear":
                    out = self.robot.clear(step["what"])
                    ev.emit("move", f"Clear the {step['what']}: {out['status']}", by=self.robot.name)
                    if out["status"] == "too_heavy":
                        too_heavy.append(step["what"])
                else:
                    out = self.robot.push_to(step["to"])
                    if out["status"] == "interrupted":
                        continue  # a message is waiting, handle it at the top of the loop
                    ev.emit("move", f"Push to {[round(v) for v in step['to']]}: {out['status']}", by=self.robot.name)
                    if out["status"] == "blocked":
                        status, blocked_by = "failed", out["by"]
                        break
                done_steps.append(step)
                i += 1

            # Judge
            result = self.eyes.judge(target, started)
            if status == "done" and not result["done"]:
                status = "failed"
            result.update(run=run_id, status=status, blocked_by=blocked_by, too_heavy=too_heavy,
                          memory=use_memory, blind=scene is None)
            ev.emit("judge", f"{result['touches']} touches, {result['seconds']} s, {status}", by="code", **result)

            # Learn
            if use_memory and status != "stopped":
                for text in mem.learn(self.brain.explain(result), run_id):
                    ev.emit("lesson", text, by=self.brain.name)
                if status == "done" and result["touches"] == 0 and not follow_up and not mem.data["route"]:
                    mem.data["route"], mem.data["job"] = done_steps, job
                    mem.data["start"], mem.data["goal"] = self.start, target
                    ev.emit("saved", f"Route saved, {len(done_steps)} steps")
            result["model_calls"] = self.brain.calls - calls_before
            if use_memory:
                mem.data["record"].append({k: result[k] for k in
                                           ("run", "status", "touches", "seconds", "model_calls", "blind")})
                mem.save()
            ev.emit("proof", f"{status}: {result['touches']} touches, {result['seconds']} s, "
                             f"{result['model_calls']} model calls", **result)
            self.last_job = job
            return result
        finally:
            self.active = False
