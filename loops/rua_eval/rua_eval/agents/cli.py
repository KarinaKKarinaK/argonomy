"""Agents driven by a subscription CLI instead of an API key: Claude Code or Codex.

The CLI gets only the robot tools, through MCP (`mcp_proxy.py` → `bridge.py`);
its built-in shell and file tools are off. Each episode runs in a fresh empty
directory outside this workspace, so no CLAUDE.md, project settings or session
history leak into the agent's context. Runs count against the CLI account's
usage limits.

These rank prompts, tools and loop ideas with a different model family than the
hackathon's required Gemini; re-check winners with Gemini once you have a key.
"""

import asyncio
import contextlib
import json
import os
import shutil
import sys
import tempfile
from collections.abc import AsyncGenerator
from pathlib import Path

from hebbian_rua import filter_sequence_actions

from rua_eval.agents.base import AgentResult, EpisodeContext
from rua_eval.agents.react import INSTRUCTIONS, FinishingRobotTools, share_space
from rua_eval.bridge import LINE_LIMIT, ToolBridge
from rua_eval.paths import episode_root
from rua_eval.shared_space import SharedSpaceTools

PROJECT_ROOT = Path(__file__).resolve().parents[2]


TOOL_TIMEOUT_SECONDS = 300  # an action sequence can run for tens of seconds
CLI_PREAMBLE = (
    "You control a real-time robot only through the rua tools; you have no shell or "
    "files. Start by calling observe. "
)
NUDGE = (
    "You stopped without calling finish, and the task is not over: {left} of {total} "
    "tool calls remain. Call observe, check where things stand, and keep working. "
    "Call finish when the task is done or you have run out of ways to try it."
)


class CliAgent:
    name = "cli"
    tools_class: type[FinishingRobotTools] = FinishingRobotTools
    effort: str | None = None  # the CLI's reasoning effort; None keeps its default
    nudges = 0  # times the CLI is resumed after it stops without calling finish
    joints = False  # whether action_sequence steps may give joint targets, not only poses

    def __init__(self, model: str | None) -> None:
        self.model = model

    def command(self, directory: Path, socket: Path, system: str, instruction: str) -> list[str]:
        raise NotImplementedError

    def resume_command(self, directory: Path, socket: Path, system: str, session: str, message: str) -> list[str]:
        """Continue the session `session` with one more user message."""
        raise NotImplementedError

    def session_id(self, stdout: str) -> str | None:
        """The session id in the CLI's JSON output, for resuming it."""
        return None

    def forget_session(self, session: str) -> None:
        """Delete the session's saved transcript; it was kept only for resuming."""

    def make_tools(self, context: EpisodeContext) -> FinishingRobotTools:
        robot = self.tools_class(context.station, context.lease, context.arm, context.cameras)
        # Two arms, a person role and the guard, as for the Gemini loops (--arm left,right,
        # --human-role, --guard; rua_eval/shared_space.py). One arm and no person: unchanged.
        robot = share_space(robot, context, self.model)
        if not self.joints:
            robot = robot.map_tools(filter_sequence_actions(lambda action: action != "joints"))
        return robot

    async def system_prompt(self, robot: FinishingRobotTools, context: EpisodeContext) -> str:
        del context
        intro, notes = INSTRUCTIONS, ""
        if isinstance(robot, SharedSpaceTools):
            notes = robot.shared_space_notes()
            if robot.two_arms:
                intro = intro.replace("one SO-101 robot arm", f"{len(robot.arms)} SO-101 robot arms", 1)
        return CLI_PREAMBLE + intro + json.dumps(await robot.context()) + notes

    @contextlib.asynccontextmanager
    async def episode(
        self, robot: FinishingRobotTools, bridge: ToolBridge, directory: Path, context: EpisodeContext
    ) -> AsyncGenerator[None]:
        """Hook for subclasses: holds once the bridge is up, before the CLI starts."""
        del robot, bridge, directory, context
        yield

    def keep_session(self, directory: Path, sessions: set[str], system: str) -> bool:
        """Return True to keep the episode's directory and sessions past `run`, e.g. for
        a debrief; the subclass then cleans them up with `cleanup`."""
        del directory, sessions, system
        return False

    def cleanup(self, directory: Path, sessions: set[str]) -> None:
        for session in sessions:
            self.forget_session(session)
        shutil.rmtree(directory, ignore_errors=True)

    def environment(self) -> dict[str, str] | None:
        return None

    def usage(self, stdout: str) -> tuple[int, int, int, str]:
        """(turns, input tokens, output tokens, final text) from the CLI's JSON output."""
        return 0, 0, 0, ""

    def proxy_arguments(self, socket: Path) -> list[str]:
        return ["-m", "rua_eval.mcp_proxy", "--socket", str(socket)]

    async def run(self, context: EpisodeContext) -> AgentResult:
        robot = self.make_tools(context)
        system = await self.system_prompt(robot, context)
        root = episode_root()
        root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix=f"{context.task}-", dir=root))
        sessions: set[str] = set()
        try:
            socket = directory / "tools.sock"
            async with (
                ToolBridge(robot, socket, context.log, context.budget.max_turns) as bridge,
                self.episode(robot, bridge, directory, context),
            ):
                command = self.command(directory, socket, system, context.instruction)
                turns = input_tokens = output_tokens = 0
                final_text, code = "", None
                for attempt in range(self.nudges + 1):
                    code, stdout = await self._run_cli(command, directory, context)
                    used = self.usage(stdout)
                    turns, input_tokens, output_tokens = turns + used[0], input_tokens + used[1], output_tokens + used[2]
                    final_text = used[3] or final_text
                    session = self.session_id(stdout)
                    if session is not None:
                        sessions.add(session)
                    left = bridge.max_calls - bridge.calls
                    if robot.finished is not None or attempt == self.nudges or left <= 0 or session is None:
                        break
                    context.log("nudge", calls_left=left)
                    message = NUDGE.format(left=left, total=bridge.max_calls)
                    command = self.resume_command(directory, socket, system, session, message)
                finished = robot.finished
                return AgentResult(
                    claimed_success=None if finished is None else finished.success,
                    report=finished.report if finished else (final_text or f"CLI exited {code}"),
                    turns=turns or bridge.calls,
                    tool_calls=bridge.calls,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    recoveries=getattr(robot, "recoveries", 0),
                )
        finally:
            if not self.keep_session(directory, sessions, system):
                self.cleanup(directory, sessions)

    async def _run_cli(self, command: list[str], directory: Path, context: EpisodeContext) -> tuple[int | None, str]:
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=directory,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self.environment(),
            limit=LINE_LIMIT,
        )
        try:
            stdout, stderr = await process.communicate()
        finally:  # also on the runner's timeout: never leave the CLI running
            if process.returncode is None:
                process.kill()
                await process.wait()
        context.log("cli_exit", code=process.returncode, stderr=stderr.decode(errors="replace")[-2000:])
        return process.returncode, stdout.decode(errors="replace")


class ClaudeCodeAgent(CliAgent):
    """`claude -p` with your Claude Code login. --model: sonnet, opus, haiku or a full ID."""

    name = "claude_code"

    def command(self, directory: Path, socket: Path, system: str, instruction: str) -> list[str]:
        return ["claude", "-p", instruction, *self._flags(directory, socket, system)]

    def resume_command(self, directory: Path, socket: Path, system: str, session: str, message: str) -> list[str]:
        return ["claude", "-p", message, "--resume", session, *self._flags(directory, socket, system)]

    def _flags(self, directory: Path, socket: Path, system: str) -> list[str]:
        config = directory / "mcp.json"
        config.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "rua": {
                            "command": sys.executable,
                            "args": self.proxy_arguments(socket),
                            "env": {"PYTHONPATH": str(PROJECT_ROOT)},
                        }
                    }
                }
            )
        )
        flags = [
            "--system-prompt", system,
            "--mcp-config", str(config), "--strict-mcp-config",
            "--tools", "",  # no built-in tools: robot tools only
            "--allowedTools", "mcp__rua",
            "--setting-sources", "",
            "--output-format", "stream-json", "--verbose",
        ]  # fmt: skip
        if not self.nudges:
            flags.append("--no-session-persistence")  # resuming needs the saved session
        if self.effort:
            flags += ["--effort", self.effort]
        return flags + (["--model", self.model] if self.model else [])

    def session_id(self, stdout: str) -> str | None:
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and event.get("session_id"):
                return event["session_id"]
        return None

    def forget_session(self, session: str) -> None:
        for path in (Path.home() / ".claude" / "projects").glob(f"*/{session}*"):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            with contextlib.suppress(OSError):  # the episode's project folder, once empty
                path.parent.rmdir()

    def environment(self) -> dict[str, str]:
        return {**os.environ, "MCP_TOOL_TIMEOUT": str(TOOL_TIMEOUT_SECONDS * 1000)}

    def usage(self, stdout: str) -> tuple[int, int, int, str]:
        for line in reversed(stdout.splitlines()):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "result":
                usage = event.get("usage") or {}
                tokens_in = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                return event.get("num_turns") or 0, tokens_in, usage.get("output_tokens") or 0, event.get("result") or ""
        return 0, 0, 0, ""


class CodexAgent(CliAgent):
    """`codex exec` with your ChatGPT login. --model: any model your Codex account offers."""

    name = "codex"

    def command(self, directory: Path, socket: Path, system: str, instruction: str) -> list[str]:
        return [*self._flags(directory, socket), f"{system}\n\nTask: {instruction}"]

    def resume_command(self, directory: Path, socket: Path, system: str, session: str, message: str) -> list[str]:
        return [*self._flags(directory, socket), "resume", session, message]

    def _flags(self, directory: Path, socket: Path) -> list[str]:
        server = "mcp_servers.rua"
        command = [
            # --ignore-user-config: none of your own MCP servers or settings
            "codex", "exec", "--json", "--skip-git-repo-check", "--ignore-user-config",
            "-C", str(directory), "-s", "read-only",
            "-c", 'approval_policy="never"',
            "-c", f'{server}.default_tools_approval_mode="approve"',  # robot tools run unprompted
            "-c", f"{server}.command={json.dumps(sys.executable)}",
            "-c", f"{server}.args={json.dumps(self.proxy_arguments(socket))}",
            "-c", f"{server}.env={{PYTHONPATH={json.dumps(str(PROJECT_ROOT))}}}",
            "-c", f"{server}.tool_timeout_sec={TOOL_TIMEOUT_SECONDS}",
        ]  # fmt: skip
        if not self.nudges:
            command.append("--ephemeral")  # resuming needs the saved session
        if self.effort:
            command += ["-c", f"model_reasoning_effort={json.dumps(self.effort)}"]
        if self.model:
            command += ["-m", self.model]
        return command

    def session_id(self, stdout: str) -> str | None:
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and event.get("type") == "thread.started":
                return event.get("thread_id")
        return None

    def forget_session(self, session: str) -> None:
        for path in (Path.home() / ".codex" / "sessions").rglob(f"rollout-*{session}.jsonl"):
            path.unlink(missing_ok=True)

    def usage(self, stdout: str) -> tuple[int, int, int, str]:
        tokens_in = tokens_out = 0
        final_text = ""
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "turn.completed":  # one per exec, not per model call
                usage = event.get("usage") or {}
                tokens_in += usage.get("input_tokens") or 0
                tokens_out += usage.get("output_tokens") or 0
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                final_text = item.get("text") or final_text
        return 0, tokens_in, tokens_out, final_text  # 0 turns: the runner counts tool calls
