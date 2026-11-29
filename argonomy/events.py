"""One event per step. The panel listens to these. Nothing on the panel is made up."""
import json
import queue
import threading
import time


class Events:
    def __init__(self, path=None):
        self.log = []
        self.subs = []
        self.path = path
        self.lock = threading.Lock()

    def emit(self, stage, text, **extra):
        """stage: job, recall, plan, move, steer, judge, lesson, saved, proof, say."""
        e = {"t": time.strftime("%H:%M:%S"), "stage": stage, "text": text, **extra}
        with self.lock:
            self.log.append(e)
            if self.path:
                with open(self.path, "a") as f:
                    f.write(json.dumps(e) + "\n")
            for q in self.subs:
                q.put(e)
        return e

    def subscribe(self):
        q = queue.Queue()
        with self.lock:
            for e in self.log:
                q.put(e)
            self.subs.append(q)
        return q
