#!/usr/bin/env python3
"""One address for the SO-101 setup: http://127.0.0.1:8790/

- /: the studio (loops_studio.html): configuration, camera and arm state, and the
  prompt for whichever agent loop is picked, viewer loops and rua_eval loops alike.
- /v/stock/..., /v/argonomy/...: each RUA viewer server, for the studio's runs.

- /viewer/ (and every viewer path): forwarded to the RUA viewer picked by the
  `rua_viewer` cookie, stock (:8793) or Argonomy (:8794). Both run side by side;
  a switch is added at the top right of the viewer page (/loops/switcher.js).
- /loops/: status, start/stop, and rua_eval runs whose terminal prompts
  (press Enter / y/n / note) are answered from the page.
Standard library only.

Every action calls ./loops.sh, so the page and the script never disagree.
POSTs need the X-Loops header and a same-origin (or absent) Origin: a browser
will not send that header cross-site without a CORS preflight, which this server
never grants, so other web pages cannot drive the arm through it.
"""

import http.client
import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOOPS = str(HERE / "loops.sh")
RUNS = HERE / "rua_eval" / "run"
STATE = HERE / ".loops"
ADDRESS = ("127.0.0.1", int(os.environ.get("LOOPS_UI_PORT", "8790")))
REAL, SIM = "http://127.0.0.1:8792", "http://127.0.0.1:8892"
VIEWERS = {"argonomy": 8794, "stock": 8793}  # the first is the default
VIEWER_NAMES = {"argonomy": "Argonomy", "stock": "Stock RUA"}
COOKIE = "rua_viewer"
RUA_PYTHON = HERE / "rua_eval" / ".venv" / "bin" / "python"
STUDIO = HERE / "loops_studio.html"
# The camera the studio shows: the first CAMERAS entry (as loops.sh uses it), else "wrist".
CAMERA = (os.environ.get("CAMERAS", "").split(";")[0].split("=")[0].strip() or "wrist")
# Cameras the browser opens itself (getUserMedia), as "name=<device label>;...": for a USB camera
# RUA's capture can't read (the "USB Camera" offers only raw uyvy422). Only the page shows
# them; the agent doesn't see them.
BROWSER_CAMERAS = [
    {"name": name.strip(), "label": label.strip()}
    for name, _, label in (e.partition("=") for e in os.environ.get("BROWSER_CAMERAS", "").split(";"))
    if name.strip() and label.strip()
]
LIVEKIT_CLIENT = HERE / "rua" / "node_modules" / "livekit-client" / "dist" / "livekit-client.umd.js"
ARM_ACTIONS = {"enable", "disable", "stop", "clear_fault"}
ARM_CODE = """
import asyncio, sys
from hebbian_rua import StationClient

async def main(url, action):
    async with StationClient(url) as station:
        # Every arm the station serves (one named "arm", or "left" and "right").
        names = [a.arm for a in (await station.state()).arms]
        for name in names:
            answer = await getattr(station.arm(name), action)()
            print(name + ": " + str(getattr(answer, "outcome", None) or answer))

asyncio.run(main(sys.argv[1], sys.argv[2]))
"""
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "content-length", "host"}
AGENTS = ["amp", "harness", "embo", "react", "noop"]
# The harness and AMP loops in a Claude Code or Codex session (loops.sh run claude-harness ...): the
# CLI's own login and model, chosen with CLI_MODEL; "default" leaves the CLI's default.
CLI_LOOPS = ["claude-harness", "codex-harness", "claude-amp", "codex-amp"]
AGENTS += CLI_LOOPS
CLI_MODEL = re.compile(r"[A-Za-z0-9._:-]{1,80}")
ROLES = ["", "collaborator", "coworker", "supervisor"]  # a person in the workspace (rua_eval/shared_space.py)
MODELS = ["gemini-4-neon", "gemini-4-hydrogen", "gemini-4-carbon", "gemini-4-argon"]
CAMERA_NAME = re.compile(r"[a-z0-9_]{1,40}")
PHONE_LABEL = re.compile(r"[a-z0-9_]{1,34}")


def fetch_json(url: str, timeout: float = 1.5) -> dict | list | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return json.loads(response.read())
    except Exception:
        return None


def reachable(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def media_base(prefer_sim: bool = False) -> tuple[str, str] | None:
    choices = ((SIM, "stand-in"),) if prefer_sim else ((REAL, "real"), (SIM, "stand-in"))
    return next(((url, label) for url, label in choices if reachable(url + "/state")), None)


def arm(url: str) -> dict | None:
    state = fetch_json(url + "/state")
    if not state or not state.get("arms"):
        return None
    a = state["arms"][0]
    tool = a.get("tool") or {}
    z = tool.get("position", [None] * 3)[2]
    return {"name": a.get("arm"), "mode": a.get("mode"), "tool_z_mm": None if z is None else round(z * 1000, 1)}


RUN_FILE = STATE / "run.json"  # written by `loops.sh run`, however it was started
RUN_LOG = STATE / "run.log"


def external_run() -> dict | None:
    """The latest `loops.sh run` (run.json), with "active" telling whether its process still runs."""
    try:
        info = json.loads(RUN_FILE.read_text())
        pid = int(info["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    command = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    info["active"] = "rua_eval" in command  # the pid is uv's once loops.sh execs it; guards pid reuse
    return info


def run_label(info: dict) -> str:
    where = "the stand-in arm" if info.get("sim") else "the REAL arm"
    role = f", person as {info['human_role']}" if info.get("human_role") else ""
    return f"{info.get('loop', '?')} ({info.get('model', '?')}) on {where}{role}: {info.get('task', '')}"


def prompt_in(tail: str) -> str | None:
    last = tail.rstrip("\n").rsplit("\n", 1)[-1] if tail else ""
    if last.rstrip().endswith("[y/n]"):
        return "yn"
    if "Note (optional)" in last:
        return "note"
    if "press Enter" in last:
        return "enter"
    return None


class Run:
    """One rua_eval run through `loops.sh run`, its output and its stdin.

    A run started elsewhere (a terminal, an agent) is shown from run.json and run.log; it can be
    stopped, and answered when it was started with LOOPS_RUN_INPUT (a FIFO on its stdin).
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        self.output = ""
        self.label = ""
        self.started = 0.0
        self.config: dict | None = None

    def active(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, agent: str, task: str, sim: bool, model: str, max_turns: int, max_seconds: int,
              camera: str = "", human_role: str = "", phones: list[str] | None = None) -> None:
        with self.lock:
            if self.active():
                raise RuntimeError("a run is already going")
            if camera and not CAMERA_NAME.fullmatch(camera):
                raise ValueError("invalid camera name")
            if any(not PHONE_LABEL.fullmatch(p) for p in phones or []):
                raise ValueError("invalid phone label")
            if agent in CLI_LOOPS and not CLI_MODEL.fullmatch(model):
                raise ValueError("invalid model name")
            # CAMERA narrows the run to one camera; empty means every camera in CAMERAS (+ PHONES).
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "GEMINI_MODEL": model, "CAMERA": camera,
                   "MAX_TURNS": str(max_turns), "MAX_SECONDS": str(max_seconds), "SIM": "1" if sim else "0",
                   "HUMAN_ROLE": human_role}
            if phones:  # the phones streaming when the run starts (else PHONES from the environment)
                env["PHONES"] = ",".join(phones)
            if agent in CLI_LOOPS:  # the CLI's model, not a Gemini one
                env.pop("GEMINI_MODEL", None)
                env["CLI_MODEL"] = "" if model == "default" else model
            self.output = ""
            self.label = (f"{agent} on {'the stand-in arm' if sim else 'the REAL arm'}"
                          + (f", person as {human_role}" if human_role else "") + f": {task}")
            self.started = time.time()
            self.config = {"loop": agent, "task": task, "model": model, "sim": sim, "human_role": human_role,
                           "max_turns": max_turns, "max_seconds": max_seconds, "camera": camera}
            self.process = subprocess.Popen(
                [LOOPS, "run", agent, task], cwd=HERE, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
            threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _read(self, process: subprocess.Popen) -> None:
        assert process.stdout is not None
        while chunk := os.read(process.stdout.fileno(), 4096):
            with self.lock:
                self.output += chunk.decode(errors="replace")
        process.wait()
        with self.lock:
            self.output += f"\n[run ended, exit code {process.returncode}]\n"

    def answer(self, text: str) -> None:
        info = self._external()
        if info is not None and info["active"]:
            if not info.get("input"):
                raise RuntimeError("this run was started in a terminal: answer it there")
            try:  # non-blocking: a FIFO with no reader would hang the request
                fd = os.open(info["input"], os.O_WRONLY | os.O_NONBLOCK)
            except OSError as error:
                raise RuntimeError(f"cannot reach the run's input: {error}") from error
            try:
                os.write(fd, (text + "\n").encode())
            finally:
                os.close(fd)
            return
        with self.lock:
            if not self.active() or self.process.stdin is None:
                raise RuntimeError("no run is waiting for input")
            self.process.stdin.write((text + "\n").encode())
            self.process.stdin.flush()
            self.output += text + "\n"

    def stop(self) -> None:
        info = self._external()
        if info is not None and info["active"]:
            pid = int(info["pid"])
            subprocess.run(["pkill", "-TERM", "-P", str(pid)], capture_output=True)  # uv's python
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            return
        with self.lock:
            if self.active():
                self.process.terminate()

    def _external(self) -> dict | None:
        """The run.json run when this studio is not running one itself and it is newer than ours."""
        if self.active():
            return None
        info = external_run()
        if info is None or (self.started and info.get("started", 0) <= self.started + 1):
            return None  # nothing, or the run this studio started (it wrote run.json too)
        return info

    def view(self) -> dict:
        info = self._external()
        if info is not None:
            try:
                tail = RUN_LOG.read_text(errors="replace")[-20000:]
            except OSError:
                tail = ""
            active = info["active"]
            if not active and "[run ended" not in tail:
                tail += "\n[run ended]\n"
            config = {k: info.get(k) for k in ("loop", "agent", "task", "model", "sim", "arms", "cameras",
                                               "extra_cameras", "human_role", "max_turns", "max_seconds")}
            return {"active": active, "label": run_label(info), "output": tail,
                    "prompt": prompt_in(tail) if active else None, "external": True,
                    "can_answer": bool(info.get("input")), "config": config, "started": info.get("started"),
                    "seconds": round(time.time() - info.get("started", time.time()))}
        with self.lock:
            tail = self.output[-20000:]
            return {"active": self.active(), "label": self.label, "output": tail,
                    "prompt": prompt_in(tail) if self.active() else None, "external": False,
                    "can_answer": True, "config": self.config, "started": self.started,
                    "seconds": round(time.time() - self.started) if self.started else 0}


RUN = Run()


def arm_detail(url: str) -> dict | None:
    """The arm's mode, joints (degrees), tool position (mm) and gripper opening (0 to 1)."""
    state = fetch_json(url + "/state")
    if not state or not state.get("arms"):
        return None
    def detail(a: dict) -> dict:
        tool = (a.get("tool") or {}).get("position")
        return {
            "name": a.get("arm"), "mode": a.get("mode"), "fault": a.get("fault"),
            "joints": [round(j * 57.29578, 1) for j in a.get("measured_joints") or []],
            "joint_names": state.get("joint_names") or [],
            "tool_mm": [round(v * 1000, 1) for v in tool] if tool else None,
            "gripper": a.get("gripper_opening"),
        }
    arms = [detail(a) for a in state["arms"]]
    return {**arms[0], "arms": arms}  # the first arm's fields, plus every arm for two-arm stations


def arm_action(action: str, sim: bool) -> str:
    if action not in ARM_ACTIONS:
        raise ValueError("unknown arm action")
    done = subprocess.run([str(RUA_PYTHON), "-I", "-c", ARM_CODE, SIM if sim else REAL, action],
                          capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError((done.stderr.strip().splitlines() or ["failed"])[-1][:300])
    return done.stdout.strip()[:300] or "done"


def recent_results(limit: int = 8) -> list[dict]:
    rows = []
    for directory in sorted(RUNS.glob("*"), reverse=True)[: limit * 3]:
        results = directory / "results.jsonl"
        if not results.exists():
            continue
        for line in results.read_text().splitlines()[-1:]:
            r = json.loads(line)
            rows.append({"run": directory.name, "agent": r.get("agent"), "success": r.get("success"),
                         "claimed": r.get("claimed_success"), "seconds": r.get("seconds"),
                         "turns": r.get("turns"), "error": r.get("error"),
                         "report": (r.get("report") or "")[:1200], "instruction": (r.get("instruction") or "")[:200]})
        if len(rows) >= limit:
            break
    return rows


def viewers() -> dict:
    out = {}
    for name, port in VIEWERS.items():
        url = f"http://127.0.0.1:{port}"
        run = fetch_json(url + "/api/runs/current") if reachable(url + "/api/health", 1) else None
        out[name] = {"up": run is not None or reachable(url + "/api/health", 1), "label": VIEWER_NAMES[name],
                     "run": ((run or {}).get("phase") or {}).get("state")}
    return out


def status(prefer_sim: bool = False) -> dict:
    media = media_base(prefer_sim)
    return {
        "station": arm(REAL), "sim": arm(SIM),
        "camera": reachable((media[0] if media else REAL) + "/cameras/" + CAMERA, 3),
        "camera_station": media[1] if media else None,
        "cameras": (fetch_json(media[0] + "/cameras") or []) if media else [],
        "viewers": viewers(),
        "run": RUN.view(), "results": recent_results(),
    }


def loops(*arguments: str, timeout: float = 150) -> str:
    done = subprocess.run([LOOPS, *arguments], cwd=HERE, capture_output=True, text=True, timeout=timeout)
    return (done.stdout + done.stderr).strip()


ACTIONS = {
    "station": lambda body: loops("station"),
    "sim": lambda body: loops("sim"),
    "stop": lambda body: loops("stop", body.get("what", "")),
    "viewer": lambda body: loops("viewer", body.get("which", "all")),
}

SWITCHER = r"""(() => {
  if (window.top !== window || document.getElementById("rua-viewer-switch")) return;
  const bar = document.createElement("div");
  bar.id = "rua-viewer-switch";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "Viewer");
  bar.style.cssText = "position:fixed;top:10px;right:14px;z-index:2147483647;display:flex;gap:2px;align-items:center;" +
    "padding:3px;border-radius:999px;background:color-mix(in srgb, Canvas 88%, transparent);backdrop-filter:blur(8px);" +
    "box-shadow:0 1px 3px rgba(0,0,0,.18),0 0 0 1px rgba(127,127,127,.25);font:500 12.5px/1 -apple-system,BlinkMacSystemFont,sans-serif;color:CanvasText";
  const style = (b, on) => { b.style.cssText = "border:0;cursor:pointer;padding:6px 11px;border-radius:999px;font:inherit;" +
    (on ? "background:CanvasText;color:Canvas" : "background:transparent;color:inherit;opacity:.75"); };
  const render = (s) => {
    bar.textContent = "";
    for (const [name, v] of Object.entries(s.viewers)) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = v.label + (v.up ? "" : " (off)") + (v.run === "running" ? " ●" : "");
      b.title = v.up ? (v.run === "running" ? "A run is going in this viewer" : "Switch to " + v.label) : "Start and switch to " + v.label;
      b.setAttribute("aria-pressed", String(name === s.selected));
      style(b, name === s.selected);
      b.onclick = async () => {
        if (name === s.selected) return;
        b.textContent = v.up ? "Switching…" : "Starting…";
        const r = await fetch("/loops/api/select", {method: "POST", headers: {"Content-Type": "application/json", "X-Loops": "1"}, body: JSON.stringify({which: name})});
        if (r.ok) location.reload(); else { const j = await r.json().catch(() => ({})); alert(j.error || "Could not switch"); render(s); }
      };
      bar.append(b);
    }
    const a = document.createElement("a");
    a.href = "/"; a.textContent = "Studio ↗"; a.title = "The studio: every agent loop in one page";
    a.style.cssText = "padding:6px 10px;color:inherit;opacity:.75;text-decoration:none";
    bar.append(a);
  };
  const load = () => fetch("/loops/api/viewers").then(r => r.json()).then(render).catch(() => {});
  document.body.append(bar); load(); setInterval(load, 4000);
})();
"""


def selected_viewer(cookie_header: str | None) -> str:
    for part in (cookie_header or "").split(";"):
        key, _, value = part.strip().partition("=")
        if key == COOKIE and value in VIEWERS:
            return value
    return next(iter(VIEWERS))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *arguments: object) -> None:
        pass

    def send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data: object, code: int = 200) -> None:
        self.send(code, json.dumps(data).encode(), "application/json")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            page = STUDIO.read_text().replace("{{MODELS}}", json.dumps(MODELS))
            self.send(200, page.encode(), "text/html; charset=utf-8")
        elif path == "/favicon.ico":
            self.send(204, b"", "image/x-icon")
        elif path in ("/loops", "/loops/"):
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
        elif path == "/loops/api/state":
            sim = "target=sim" in self.path
            self.send_json({"arm": arm_detail(SIM if sim else REAL), "target": "sim" if sim else "real"})
        elif path == "/loops/switcher.js":
            self.send(200, SWITCHER.encode(), "text/javascript; charset=utf-8")
        elif path == "/loops/livekit-client.js":
            if LIVEKIT_CLIENT.is_file():
                self.send(200, LIVEKIT_CLIENT.read_bytes(), "text/javascript; charset=utf-8")
            else:
                self.send(503, b"LiveKit client is not installed; run loops/setup.sh", "text/plain")
        elif path == "/loops/api/viewers":
            self.send_json({"selected": selected_viewer(self.headers.get("Cookie")), "viewers": viewers()})
        elif path == "/loops/api/status":
            prefer_sim = parse_qs(urlsplit(self.path).query).get("target") == ["sim"]
            self.send_json({**status(prefer_sim), "selected": selected_viewer(self.headers.get("Cookie"))})
        elif path == "/loops/api/cameras":
            media = media_base(parse_qs(urlsplit(self.path).query).get("target") == ["sim"])
            listed = (fetch_json(media[0] + "/cameras") or []) if media else []
            station = [c.get("name") for c in listed if isinstance(c, dict) and c.get("name")] if isinstance(listed, list) else []
            self.send_json({"station": station or [CAMERA], "browser": BROWSER_CAMERAS})
        elif path == "/loops/api/livekit-access":
            prefer_sim = parse_qs(urlsplit(self.path).query).get("target") == ["sim"]
            media = media_base(prefer_sim)
            access = fetch_json(media[0] + "/media/access-token") if media else None
            if isinstance(access, dict) and access.get("server_url") and access.get("token"):
                self.send_json(access)
            else:
                self.send_json({"error": "LiveKit is not ready on the selected station"}, 503)
        elif path == "/loops/api/camera":
            query = parse_qs(urlsplit(self.path).query)
            name = query.get("name", [CAMERA])[0]
            if not CAMERA_NAME.fullmatch(name):
                self.send(400, b"invalid camera name", "text/plain")
                return
            media = media_base(query.get("target") == ["sim"])
            if media is None:
                self.send(503, b"station is down", "text/plain")
                return
            try:
                with urllib.request.urlopen(media[0] + "/cameras/" + name, timeout=3) as response:
                    self.send(200, response.read(), "image/jpeg")
            except Exception:
                self.send(503, b"", "text/plain")
        else:
            self.forward()

    def do_HEAD(self) -> None:  # noqa: N802
        self.forward()

    def do_PUT(self) -> None:  # noqa: N802
        self.forward()

    def do_DELETE(self) -> None:  # noqa: N802
        self.forward()

    def do_PATCH(self) -> None:  # noqa: N802
        self.forward()

    def forward(self) -> None:
        """Pass the request to a viewer, streaming the reply (event streams too): /v/<name>/...
        to that viewer, anything else to the one the cookie selects."""
        name, path = selected_viewer(self.headers.get("Cookie")), self.path
        parts = self.path.split("/", 3)
        if len(parts) >= 3 and parts[1] == "v" and parts[2] in VIEWERS:
            name, path = parts[2], "/" + (parts[3] if len(parts) > 3 else "")
        connection = http.client.HTTPConnection("127.0.0.1", VIEWERS[name], timeout=None)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        headers["Host"] = f"{ADDRESS[0]}:{ADDRESS[1]}"
        headers["Accept-Encoding"] = "identity"
        try:
            connection.request(self.command, path, body=body, headers=headers)
            reply = connection.getresponse()
        except OSError:
            self.send(502, f"The {VIEWER_NAMES[name]} viewer is not running. Start it from /loops/ or switch viewer.".encode(),
                      "text/plain; charset=utf-8")
            return
        kind = reply.getheader("Content-Type") or ""
        page = self.command == "GET" and kind.startswith("text/html") and path.split("?")[0].startswith("/viewer")
        self.send_response(reply.status)
        for key, value in reply.getheaders():
            if key.lower() not in HOP and not (page and key.lower() in ("etag", "last-modified")):
                self.send_header(key, value)
        if page:  # add the viewer switch; script-src 'self' allows it
            html = reply.read().replace(b"</head>", b'<script src="/loops/switcher.js" defer></script></head>', 1)
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html)
            return
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            while chunk := reply.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            connection.close()

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.startswith("/loops/"):
            self.forward()
            return
        origin = self.headers.get("Origin")
        if self.headers.get("X-Loops") != "1" or (origin and origin != f"http://{ADDRESS[0]}:{ADDRESS[1]}"):
            self.send_json({"error": "refused: not from this page"}, 403)
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        try:
            if self.path == "/loops/api/arm":
                self.send_json({"ok": True, "output": arm_action(str(body.get("action")), bool(body.get("sim")))})
                return
            if self.path == "/loops/api/phone-invite":
                label = str(body.get("label", "")).strip().lower()
                if not PHONE_LABEL.fullmatch(label):
                    raise ValueError("use 1–34 lowercase letters, digits or underscores for the phone label")
                media = media_base(body.get("sim") is True)
                if media is None:
                    raise ValueError("RUA station is down. Select Start stand-in or connect the SO-101 and select Start station")
                request = urllib.request.Request(
                    media[0] + "/media/phone-invites", data=json.dumps({"label": label}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST")
                try:
                    with urllib.request.urlopen(request, timeout=10) as response:
                        self.send_json({**json.load(response), "station": media[1]})
                except urllib.error.HTTPError as error:
                    detail = error.read().decode(errors="replace")[:300]
                    raise ValueError(detail or "LiveKit phone invite failed") from error
                return
            if self.path == "/loops/api/select":
                which = body.get("which")
                if which not in VIEWERS:
                    raise ValueError("unknown viewer")
                if not reachable(f"http://127.0.0.1:{VIEWERS[which]}/api/health", 1):
                    loops("viewer", which)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Set-Cookie", f"{COOKIE}={which}; Path=/; Max-Age=31536000; SameSite=Lax")
                self.end_headers()
                self.wfile.write(b'{"ok": true}')
                return
            if self.path == "/loops/api/run":
                task = str(body.get("task", "")).strip()
                agent = body.get("agent")
                if not task or agent not in AGENTS:
                    raise ValueError("choose a loop and write a task")
                role = str(body.get("human_role") or "")
                if role not in ROLES:
                    raise ValueError(f"unknown person role {role!r}")
                RUN.start(agent, task, bool(body.get("sim")), str(body.get("model") or MODELS[0]),
                          int(body.get("max_turns") or 30), int(body.get("max_seconds") or 600),
                          str(body.get("camera") or ""), role,
                          [str(p) for p in body.get("phones") or [] if isinstance(p, str)])
                self.send_json({"ok": True})
            elif self.path == "/loops/api/run/answer":
                RUN.answer(str(body.get("text", "")))
                self.send_json({"ok": True})
            elif self.path == "/loops/api/run/stop":
                RUN.stop()
                self.send_json({"ok": True})
            elif self.path.startswith("/loops/api/action/") and self.path.rsplit("/", 1)[1] in ACTIONS:
                self.send_json({"ok": True, "output": ACTIONS[self.path.rsplit("/", 1)[1]](body)})
            else:
                self.send_json({"error": "unknown action"}, 404)
        except Exception as error:  # noqa: BLE001
            self.send_json({"error": str(error)}, 400)


if __name__ == "__main__":
    STATE.mkdir(exist_ok=True)
    server = ThreadingHTTPServer(ADDRESS, Handler)
    print(f"loops UI on http://{ADDRESS[0]}:{ADDRESS[1]}/", flush=True)
    server.serve_forever()
