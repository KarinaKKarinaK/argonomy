"""Serve an episode's robot tools to an external agent CLI.

The evaluator keeps the lease and runs every tool call here, so scoring, logging
and the turn budget work the same for any agent. `mcp_proxy.py` exposes this
Unix-socket service to Claude Code or Codex as an MCP server.

Protocol: one JSON object per line.
    {"op": "list"}                                  -> {"tools": [RobotToolSpec, ...]}
    {"op": "call", "name": ..., "arguments": {...}} -> {"text", "is_error", "images": [{"camera", "data"}]}
"""

import asyncio
import base64
import json
from collections.abc import Callable
from pathlib import Path
from types import TracebackType

from hebbian_rua import RobotToolCall, RobotTools

LINE_LIMIT = 64 * 1024 * 1024  # camera images travel base64-encoded in one line
NO_FOLLOW_UP_OBSERVATION = {"observe", "finish", "preview_pose", "python", "done"}


class ToolBridge:
    def __init__(
        self,
        robot: RobotTools,
        socket_path: Path,
        log: Callable[..., None],
        max_calls: int,
    ) -> None:
        self.robot = robot
        self.socket_path = socket_path
        self.log = log
        self.max_calls = max_calls
        self.calls = 0
        self.lock = asyncio.Lock()  # robot tools run one call at a time
        self.server: asyncio.Server | None = None

    async def __aenter__(self) -> "ToolBridge":
        self.server = await asyncio.start_unix_server(
            self._serve, path=str(self.socket_path), limit=LINE_LIMIT
        )
        return self

    async def __aexit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await reader.readline():
                request = json.loads(line)
                if request["op"] == "list":
                    reply = {
                        "tools": [
                            {"name": t.name, "description": t.description, "parameters_schema": t.parameters_schema}
                            for t in self.robot.tools
                        ]
                    }
                else:
                    reply = await self.call(request["name"], request.get("arguments") or {})
                writer.write(json.dumps(reply).encode() + b"\n")
                await writer.drain()
        finally:
            writer.close()

    async def call(self, name: str, arguments: dict) -> dict:
        async with self.lock:
            if self.calls >= self.max_calls and name != "finish":
                text = f"Tool budget of {self.max_calls} calls exhausted. Call finish now."
                return {"text": text, "is_error": True, "images": []}
            self.calls += 1
            [result] = await self.robot.execute([RobotToolCall(f"call-{self.calls}", name, arguments)])
            text, images = result.text, dict(result.cameras)
            if name not in NO_FOLLOW_UP_OBSERVATION and not (result.halt or result.interrupted):
                observation = await self.robot.observe()
                text += "\n\nObservation after this action:\n" + observation.text
                images.update(observation.cameras)
            self.log(
                "tool",
                name=name,
                arguments=arguments,
                is_error=result.is_error,
                text=result.text[:2000],
            )
            return {
                "text": text,
                "is_error": result.is_error,
                "images": [
                    {"camera": camera, "data": base64.b64encode(jpeg).decode()}
                    for camera, jpeg in images.items()
                ],
            }
