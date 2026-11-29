"""PANEL SEAT. A tiny server for the panel. Standard library only."""
import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PANEL = Path(__file__).resolve().parent.parent / "web" / "panel.html"


def serve(session, world=None, port=8800):
    events, memory = session.events, session.memory

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/":
                self._send(PANEL.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/state":
                self._send(memory.data)
            elif self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                q = events.subscribe()
                try:
                    while True:
                        try:
                            line = "data: " + json.dumps(q.get(timeout=15)) + "\n\n"
                        except queue.Empty:
                            line = ": keep alive\n\n"
                        self.wfile.write(line.encode())
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self.send_error(404)

        def do_POST(self):
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                return self.send_error(400, "not JSON")
            if self.path == "/run":
                job = str(body.get("job", "")).strip()[:300]
                if not job or session.active:
                    return self._send({"ok": False, "why": "empty job or a run is active"})
                if hasattr(session.eyes, "blind"):
                    session.eyes.blind = bool(body.get("blind"))
                threading.Thread(target=session.run, args=(job,),
                                 kwargs={"use_memory": bool(body.get("memory", True))}, daemon=True).start()
            elif self.path == "/say":
                text = str(body.get("text", "")).strip()[:300]
                if text:
                    threading.Thread(target=session.say, args=(text,), daemon=True).start()
            elif self.path == "/lesson":
                try:
                    memory.toggle(int(body["i"]), body["on"])
                except (KeyError, ValueError, IndexError, TypeError):
                    return self.send_error(400, "bad lesson")
            elif self.path == "/reset" and world is not None:
                world.reset()  # fake table only: the judge sets the course up again
            else:
                return self.send_error(404)
            self._send({"ok": True})

    # ponytail: no login, bound to this machine only. Do not expose it on the venue network.
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
