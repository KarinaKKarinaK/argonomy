"""Code-as-policy CLI agents after Apple's AMP1 ("On Agentic Manipulation Policies").

AMP1 controls the robot by writing Python in a persistent kernel: the model gets
one `python` tool (plus `finish`), calls the robot SDK from its own code, sees an
image only when its code calls `show()`, and writes its own helpers as it goes.
Here the SDK is RUA's robot tools (`robot.observe()`, `robot.action_sequence(...)`,
...), run by the evaluator; the kernel (`rua_eval/kernel.py`) reaches them over
a Unix socket from a bwrap sandbox with no network, no project sources and no
home directory, so the model's code cannot touch the station or :8782 directly.

What AMP1 has that this does not: the simulator pausing while the model thinks
(RUA runs in real time), depth, camera calibration and the perception SDK (scene
model, segmentation, IK and collision checks), and a step budget for motion.

`*_amp_practice` adds AMP1+'s memory: a workspace folder that persists across
episodes (`run/workspaces/<agent>/`, as ./workspace in the kernel), and a debrief
after each episode in which the same CLI session is told the official result and
edits the workspace with python, the robot disconnected.
"""

import asyncio
import base64
import contextlib
import json
import os
import shutil
import sys
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from pathlib import Path

from hebbian_rua import (
    RobotToolCall,
    RobotToolResult,
    RobotTools,
    RobotToolSpec,
    filter_sequence_actions,
)
from hebbian_rua.client.llm.robot_tools import CallWrapper
from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import to_jsonable_python

from rua_eval.shared_space import SharedSpaceTools, guard_from_environment
from rua_eval.agents.base import EpisodeContext
from rua_eval.agents.cli import ClaudeCodeAgent, CliAgent, CodexAgent
from rua_eval.agents.harness import PersistentRobotTools, keep_going
from rua_eval.agents.react import FinishingRobotTools
from rua_eval.bridge import LINE_LIMIT, NO_FOLLOW_UP_OBSERVATION, ToolBridge

PROJECT_ROOT = Path(__file__).resolve().parents[2]
KERNEL = PROJECT_ROOT / "rua_eval" / "kernel.py"
PROMPT = PROJECT_ROOT / "rua_eval" / "prompts" / "amp1_rua.md"
WORKSPACES = PROJECT_ROOT / "run" / "workspaces"
OUT_CHARS = 20_000  # per stream, as AMP1
MAX_CELL_SECONDS = 600
KERNEL_GRACE_SECONDS = (
    60  # past a cell's timeout before the kernel is killed and restarted
)
START_SECONDS = 30
WORKSPACE_MAX_BYTES = 60_000  # AMP1+'s default per-task limit
DEBRIEF_CALLS = 15
EPISODE_OVER = (
    "The episode is over: the robot is disconnected. Edit ./workspace, then call done."
)

RobotCall = Callable[[str, dict], Awaitable[dict]]


class PythonArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    timeout_s: float = Field(default=120, gt=0, le=MAX_CELL_SECONDS)


class DoneArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(description="What you changed in ./workspace and why.")


PYTHON_SPEC = RobotToolSpec(
    name="python",
    description=(
        "Run Python in your persistent kernel (variables survive between calls). Preloaded: "
        "robot (the robot SDK), np, Image, show. Returns the error, stdout, stderr and the "
        "images that show() attached."
    ),
    parameters_schema=PythonArguments.model_json_schema(),
)
DONE_SPEC = RobotToolSpec(
    name="done",
    description="End the debrief once ./workspace holds what you want later episodes to find.",
    parameters_schema=DoneArguments.model_json_schema(),
)


def truncate(text: str, limit: int = OUT_CHARS) -> str:
    return (
        text
        if len(text) <= limit
        else text[:limit] + f"\n... ({len(text) - limit} characters cut)"
    )


def sandbox_command(directory: Path, socket: Path, workspace: Path | None) -> list[str]:
    """The kernel's command line, sandboxed for this platform.

    Linux: bwrap. System libraries, Python and the venv are read-only, the episode
    directory is writable, and nothing else is there: no network, no other files.
    macOS: sandbox-exec (untested here; see `macos_profile`). RUA_EVAL_KERNEL_SANDBOX=off
    runs the kernel unsandboxed: only for a supervised session you trust.
    """
    venv = Path(sys.prefix)
    python = [str(venv / "bin" / "python"), "-I"]
    mode = os.environ.get("RUA_EVAL_KERNEL_SANDBOX", "auto")
    if mode == "off":
        return [*python, str(KERNEL), "--socket", str(socket)]
    if sys.platform == "darwin":
        if (
            workspace is not None
        ):  # no bind mounts on macOS: a link, allowed by the profile
            link = directory / "workspace"
            if not link.exists():
                link.symlink_to(workspace, target_is_directory=True)
        profile = macos_profile(directory, socket, workspace)
        return [
            "sandbox-exec",
            "-p",
            profile,
            *python,
            str(KERNEL),
            "--socket",
            str(socket),
        ]
    if shutil.which("bwrap") is None:
        raise RuntimeError(
            "the python kernel needs bwrap (apt install bubblewrap), or RUA_EVAL_KERNEL_SANDBOX=off"
        )
    command = ["bwrap"]
    for system in ("/usr", "/lib", "/lib64", "/bin", "/etc"):
        if Path(system).exists():
            command += ["--ro-bind", system, system]
    command += [
        "--ro-bind", sys.base_prefix, sys.base_prefix,
        "--ro-bind", str(venv), str(venv),
        "--ro-bind", str(KERNEL), "/kernel/kernel.py",
        "--bind", str(directory), str(directory),
    ]  # fmt: skip
    if workspace is not None:
        command += ["--bind", str(workspace), str(directory / "workspace")]
    command += [
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--unshare-all", "--die-with-parent", "--new-session",
        "--setenv", "HOME", str(directory), "--setenv", "MPLCONFIGDIR", "/tmp",
        "--chdir", str(directory),
        *python, "/kernel/kernel.py", "--socket", str(socket),
    ]  # fmt: skip
    return command


def macos_profile(directory: Path, socket: Path, workspace: Path | None) -> str:
    """A sandbox-exec profile: no network but the kernel's socket, no reads or writes in
    the home directory except Python, the venv, this file and the episode directory."""

    def quote(path: Path | str) -> str:
        return json.dumps(str(Path(path).resolve()))

    readable = [
        sys.prefix,
        sys.base_prefix,
        directory,
        *([workspace] if workspace else []),
    ]
    writable = [directory, *([workspace] if workspace else [])]
    return "\n".join([
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        f"(allow network-outbound (remote unix-socket (path-literal {quote(socket)})))",
        f"(deny file-read* (subpath {quote(Path.home())}))",
        f"(deny file-write* (subpath {quote(Path.home())}))",
        "(allow file-read-metadata)",
        *(f"(allow file-read* (subpath {quote(path)}))" for path in readable),
        f"(allow file-read* (literal {quote(KERNEL)}))",
        *(f"(allow file-write* (subpath {quote(path)}))" for path in writable),
    ])  # fmt: skip


class Kernel:
    """One sandboxed kernel process and its socket; robot requests go to `robot_call`."""

    def __init__(
        self, directory: Path, robot_call: RobotCall, workspace: Path | None = None
    ) -> None:
        self.directory = directory
        self.socket = directory / "kernel.sock"
        self.robot_call = robot_call
        self.workspace = workspace
        self.process: asyncio.subprocess.Process | None = None
        self.server: asyncio.Server | None = None
        self.stream: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None

    async def start(self) -> None:
        connected: asyncio.Future = asyncio.get_running_loop().create_future()

        async def on_connect(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            if not connected.done():
                connected.set_result((reader, writer))

        self.socket.unlink(missing_ok=True)
        self.server = await asyncio.start_unix_server(
            on_connect, path=str(self.socket), limit=LINE_LIMIT
        )
        if self.workspace is not None and sys.platform != "darwin":
            (self.directory / "workspace").mkdir(
                exist_ok=True
            )  # the bind mount's target
        # bwrap sets its own --chdir and HOME; sandbox-exec (macOS) and the unsandboxed
        # kernel inherit them, so start in the episode directory, the one place writable.
        environment = {**os.environ, "HOME": str(self.directory), "MPLCONFIGDIR": str(self.directory)}
        self.process = await asyncio.create_subprocess_exec(
            *sandbox_command(self.directory, self.socket, self.workspace),
            cwd=self.directory,
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        waiter = asyncio.ensure_future(self.process.wait())
        done, _ = await asyncio.wait(
            {connected, waiter},
            timeout=START_SECONDS,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if connected not in done:
            stderr = (
                b""
                if self.process.stderr is None or not waiter.done()
                else await self.process.stderr.read()
            )
            await self.close()
            raise RuntimeError(
                f"the python kernel did not start: {stderr.decode(errors='replace')[-2000:]}"
            )
        waiter.cancel()
        self.stream = connected.result()

    async def run(self, code: str, timeout_s: float) -> dict:
        """Run one cell. A kernel stuck past its timeout is restarted (its variables lost)."""
        if self.stream is None:
            await self.start()
        try:
            return await asyncio.wait_for(
                self._run(code, timeout_s), timeout_s + KERNEL_GRACE_SECONDS
            )
        except (TimeoutError, ConnectionError, json.JSONDecodeError) as error:
            await self.close()
            await self.start()
            note = (
                "the kernel stopped answering"
                if isinstance(error, TimeoutError)
                else f"the kernel died ({error})"
            )
            return {
                "stdout": "",
                "stderr": "",
                "images": [],
                "error": f"{note}; it was restarted and its variables are gone.",
            }

    async def _run(self, code: str, timeout_s: float) -> dict:
        assert self.stream is not None
        reader, writer = self.stream
        writer.write(
            json.dumps({"op": "exec", "code": code, "timeout_s": timeout_s}).encode()
            + b"\n"
        )
        await writer.drain()
        while line := await reader.readline():
            message = json.loads(line)
            if message.get("op") == "result":
                return message
            reply = await self.robot_call(
                message["name"], message.get("arguments") or {}
            )
            writer.write(json.dumps(reply).encode() + b"\n")
            await writer.drain()
        raise ConnectionError("the kernel closed its socket")

    async def close(self) -> None:
        if self.stream is not None:
            self.stream[1].close()
            self.stream = None
        if self.process is not None and self.process.returncode is None:
            self.process.kill()
            await self.process.wait()
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
            self.server = None
        self.socket.unlink(missing_ok=True)


class CodeRobotTools(PersistentRobotTools):
    """`python` and `finish` for the CLI; the robot tools live behind `robot` in the kernel.

    `finish` follows the harness rules (agents/harness.py): an early give-up is refused
    a limited number of times. In a debrief, `done` replaces `finish` and the kernel's
    robot calls are refused.
    """

    kernel: Kernel | None = None
    log: Callable[..., None] = staticmethod(lambda event, **fields: None)
    deadline = float("inf")  # time.monotonic() at which the runner ends the episode
    robot_calls = 0
    debriefing = False
    done: DoneArguments | None = None
    joints = False

    @property
    def yields(self) -> int:  # type: ignore[override]
        """The guard runs on the kernel's tools; report its count."""
        inner = self.__dict__.get("_inner")
        return getattr(inner, "yields", 0) if inner is not None else 0

    @property
    def inner(self) -> RobotTools:
        """The plain robot tools the kernel's `robot` calls."""
        if "_inner" not in self.__dict__:
            # The arms, person role and guard set on these tools (gemini_amp's tools_for)
            # carry over, so robot.action_sequence(...) in the kernel moves both arms.
            robot = SharedSpaceTools(self.station, self.lease, self.arm, self.cameras).share_space(
                self.arms or (self.arm,), self.role, self.guard
            )
            if not self.joints:
                robot = robot.map_tools(
                    filter_sequence_actions(lambda action: action != "joints")
                )
            self.__dict__["_inner"] = robot
        return self.__dict__["_inner"]

    @property
    def tools(self) -> list[RobotToolSpec]:
        if self.debriefing:
            return [PYTHON_SPEC, DONE_SPEC]
        finish = next(t for t in super().tools if t.name == "finish")
        return [PYTHON_SPEC, finish]

    async def robot_call(self, name: str, arguments: dict) -> dict:
        if self.debriefing:
            return {"text": EPISODE_OVER, "data": None, "is_error": True, "images": []}
        if name not in {t.name for t in self.inner.tools}:
            names = ", ".join(t.name for t in self.inner.tools)
            text = f"robot has no tool {name!r}; its tools are {names}."
            return {"text": text, "data": None, "is_error": True, "images": []}
        self.robot_calls += 1
        [result] = await self.inner.execute(
            [RobotToolCall(f"robot-{self.robot_calls}", name, arguments)]
        )
        self.log(
            "robot",
            name=name,
            arguments=arguments,
            is_error=result.is_error,
            text=result.text[:2000],
        )
        text, cameras = result.text, dict(result.cameras)
        if name not in NO_FOLLOW_UP_OBSERVATION and not (
            result.halt or result.interrupted
        ):
            observation = (
                await self.inner.observe()
            )  # as the bridge does for plain agents
            text += "\n\nObservation after this action:\n" + observation.text
            cameras.update(observation.cameras)
        return {
            "text": text,
            "data": to_jsonable_python(result.data, fallback=str),
            "is_error": result.is_error,
            "images": [
                {"camera": c, "data": base64.b64encode(j).decode()}
                for c, j in cameras.items()
            ],
        }

    def budget_line(self) -> str:
        calls = f"call {self.total_calls - self.calls_left()} of {self.total_calls}, {self.calls_left()} left"
        if self.debriefing:
            return f"[debrief {calls}]"
        seconds = self.deadline - time.monotonic()
        clock = f"; {seconds:.0f} s left" if seconds != float("inf") else ""
        return f"[{calls}{clock}; {self.robot_calls} robot calls so far]"

    async def execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None = None,
        *,
        expected_revision: int | None = None,
        expected_revisions: Mapping[str, int] | None = None,
    ) -> list[RobotToolResult]:
        names = [call.name for call in calls]
        if names == ["python"]:
            return [await self._python(calls[0])]
        if names == ["done"] and self.debriefing:
            self.done = DoneArguments.model_validate(calls[0].arguments)
            return [
                RobotToolResult(calls[0], "done", is_error=False, data={"done": True})
            ]
        if names == ["finish"] and not self.debriefing:
            return await super().execute(
                calls,
                wrap,
                expected_revision=expected_revision,
                expected_revisions=expected_revisions,
            )
        allowed = ", ".join(t.name for t in self.tools)
        text = f"Call one tool at a time: {allowed}. The robot is reached from python, as robot.<tool>(...)."
        return [RobotToolResult(call, text, is_error=True, data=text) for call in calls]

    async def _python(self, call: RobotToolCall) -> RobotToolResult:
        try:
            arguments = PythonArguments.model_validate(call.arguments)
        except ValueError as error:
            return RobotToolResult(call, str(error), is_error=True, data=str(error))
        assert self.kernel is not None
        reply = await self.kernel.run(arguments.code, arguments.timeout_s)
        parts = [self.budget_line()]
        if reply.get("error"):
            parts.append(truncate(reply["error"]))
        for stream in ("stdout", "stderr"):
            if reply.get(stream):
                parts.append(f"{stream}:\n{truncate(reply[stream])}")
        if len(parts) == 1:
            parts.append("(no output)")
        images = reply.get("images") or []
        cameras = {
            f"{n}. {image['caption']}": base64.b64decode(image["data"])
            for n, image in enumerate(images, 1)
        }
        text = "\n".join(parts)
        return RobotToolResult(
            call, text, is_error=bool(reply.get("error")), data=text, cameras=cameras
        )


def sdk_reference(robot: RobotTools) -> str:
    return "\n\n".join(
        f"### robot.{t.name}(...)\n\n{t.description}\n\nParameters (JSON schema):\n"
        f"```json\n{json.dumps(t.parameters_schema)}\n```"
        for t in robot.tools
    )


WORKSPACE_NOTE = (
    "\n**Your workspace.** `./workspace` holds notes and code that you wrote in debriefs after "
    "earlier episodes with this robot (other tasks or layouts). Read it first "
    "(`print(open('workspace/README.md').read())` if it has one) and reuse what applies; "
    "check every number it gives against what you see. Edits you make during the episode are "
    "kept, but the debrief afterwards is where to record what you learned.\n"
)


def kernel_notes(robot: CodeRobotTools) -> str:
    """Two-arm and person notes, phrased for robot.<tool>(...) calls in the kernel."""
    inner = robot.inner
    notes = inner.shared_space_notes() if hasattr(inner, "shared_space_notes") else ""
    if not notes:
        return ""
    return "\n\n## Arms and people\n(These tools are `robot.<tool>(...)` in your kernel.)" + notes


class CodeAgent(CliAgent):
    """Mixin over ClaudeCodeAgent or CodexAgent: python + finish, harness rules."""

    tools_class: type[FinishingRobotTools] = CodeRobotTools
    effort = "high"
    nudges = 2
    workspace: Path | None = None  # set by the practice agents

    def make_tools(self, context: EpisodeContext) -> FinishingRobotTools:
        robot = self.tools_class(
            context.station, context.lease, context.arm, context.cameras
        )
        assert isinstance(robot, CodeRobotTools)
        # Only the kernel's robot tools (robot.inner) take the arms, person role and guard,
        # as in gemini_amp; the CLI's own tools stay python + finish. Set before the system
        # prompt builds robot.inner.
        guard = guard_from_environment(context.cameras, self.model, context.guard)
        if context.guard and guard is None:
            context.log("guard_unavailable", reason="the guard needs a camera and a model")
        robot.arms, robot.role, robot.guard = context.arms or (context.arm,), context.human_role, guard
        robot.joints = self.joints
        return robot

    async def system_prompt(
        self, robot: FinishingRobotTools, context: EpisodeContext
    ) -> str:
        del context
        assert isinstance(robot, CodeRobotTools)
        return (
            PROMPT.read_text()
            .replace("{workspace}", WORKSPACE_NOTE if self.workspace else "")
            .replace("{tools}", sdk_reference(robot.inner))
            .replace("{context}", json.dumps(await robot.inner.context()))
        ) + kernel_notes(robot)

    @contextlib.asynccontextmanager
    async def episode(
        self,
        robot: FinishingRobotTools,
        bridge: ToolBridge,
        directory: Path,
        context: EpisodeContext,
    ) -> AsyncGenerator[None]:
        assert isinstance(robot, CodeRobotTools)
        keep_going(robot, bridge)
        robot.joints = self.joints
        robot.log = context.log
        robot.deadline = time.monotonic() + context.budget.max_seconds
        robot.kernel = Kernel(directory, robot.robot_call, self.workspace)
        try:
            await robot.kernel.start()
            yield
        finally:
            await robot.kernel.close()


class ClaudeCodeAmpAgent(CodeAgent, ClaudeCodeAgent):
    name = "claude_code_amp"


class CodexAmpAgent(CodeAgent, CodexAgent):
    name = "codex_amp"


DEBRIEF = (
    "The episode is over, and this is your debrief. Official result: {result}. You {claimed}. "
    "The episode ended {how} after {calls} tool calls.\n\n"
    "Edit ./workspace with python so that later episodes of this robot do better: notes "
    "(README.md: what works, what fails, the numbers worth reusing and how you checked them) and "
    "Python helpers they can import from ./workspace. Later episodes may be other tasks or "
    "other layouts, so keep what is general, not this layout's object positions. Keep it under "
    "{limit} bytes in all; tidy what is there rather than only appending. The robot is "
    "disconnected: robot calls fail. You have {debrief_calls} calls; call done when finished."
)


def debrief_message(record: dict) -> str:
    """What the debrief is told: only the official success, how the episode ended and
    its calls, as AMP1+'s debrief; never the scorer's privileged detail."""
    claimed = {
        None: "did not call finish",
        True: "claimed success",
        False: "claimed failure",
    }
    if record["error"]:
        how = f"by {record['error'].split(':')[0]}"
    elif record["claimed_success"] is None:
        how = "without finish"
    else:
        how = "when you called finish"
    return DEBRIEF.format(
        result="success" if record["success"] else "failure",
        claimed=claimed[record["claimed_success"]],
        how=how,
        calls=record["tool_calls"],
        limit=WORKSPACE_MAX_BYTES,
        debrief_calls=DEBRIEF_CALLS,
    )


class PracticeAgent(CodeAgent):
    """CodeAgent plus a persistent workspace and a debrief after each episode."""

    pending: tuple[Path, set[str], str] | None = None

    def __init__(self, model: str | None) -> None:
        super().__init__(model)
        folder = self.name + (f"-{model}" if model else "")
        self.workspace = WORKSPACES / folder
        self.workspace.mkdir(parents=True, exist_ok=True)

    def keep_session(self, directory: Path, sessions: set[str], system: str) -> bool:
        if self.pending is not None:  # a debrief that never ran
            self.cleanup(*self.pending[:2])
        self.pending = (directory, sessions, system)
        return True

    async def debrief(self, context: EpisodeContext, record: dict) -> dict:
        """Resume the episode's CLI session with the official result; it edits the workspace."""
        if self.pending is None:
            return {}
        directory, sessions, system = self.pending
        workspace = self.workspace
        assert workspace is not None
        self.pending = None
        try:
            if not sessions:
                return {"debrief": "skipped: no CLI session to resume"}
            session = next(iter(sessions))  # resuming keeps the session id
            robot = CodeRobotTools(
                context.station, context.lease, context.arm, context.cameras
            )
            robot.debriefing = True
            socket = directory / "tools.sock"
            socket.unlink(missing_ok=True)
            async with ToolBridge(robot, socket, context.log, DEBRIEF_CALLS) as bridge:
                keep_going(robot, bridge)
                robot.kernel = Kernel(directory, robot.robot_call, self.workspace)
                try:
                    await robot.kernel.start()
                    message = debrief_message(record)
                    command = self.resume_command(
                        directory, socket, system, session, message
                    )
                    _, stdout = await self._run_cli(command, directory, context)
                    session_after = self.session_id(stdout)
                    if session_after:
                        sessions.add(session_after)
                finally:
                    await robot.kernel.close()
            used = self.usage(stdout)
            size = sum(p.stat().st_size for p in workspace.rglob("*") if p.is_file())
            context.log(
                "debrief",
                done=robot.done.summary if robot.done else None,
                workspace_bytes=size,
            )
            return {
                "debrief_tool_calls": bridge.calls,
                "debrief_input_tokens": used[1],
                "debrief_output_tokens": used[2],
                "workspace_bytes": size,
                "workspace_over_limit": size > WORKSPACE_MAX_BYTES,
            }
        finally:
            self.cleanup(directory, sessions)


class ClaudeCodeAmpPracticeAgent(PracticeAgent, ClaudeCodeAgent):
    name = "claude_code_amp_practice"


class CodexAmpPracticeAgent(PracticeAgent, CodexAgent):
    name = "codex_amp_practice"


def reset_workspace(name: str, model: str | None = None) -> None:
    """Delete a practice agent's workspace, to start learning from nothing."""
    shutil.rmtree(
        WORKSPACES / (name + (f"-{model}" if model else "")), ignore_errors=True
    )
