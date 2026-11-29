"""The code-as-policy kernel, its sandbox and the python tool, without a station or CLI."""

import asyncio
import base64
import io
import shutil
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from hebbian_rua import RobotToolCall
from PIL import Image

from rua_eval.agents.code import (
    PROJECT_ROOT,
    CodeRobotTools,
    Kernel,
    debrief_message,
)

SANDBOX = "sandbox-exec" if sys.platform == "darwin" else "bwrap"
pytestmark = pytest.mark.skipif(
    shutil.which(SANDBOX) is None, reason=f"needs {SANDBOX}"
)
NONE = cast(Any, None)


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    """A short directory: a Unix socket path must fit 104 bytes on macOS."""
    directory = Path(tempfile.mkdtemp(prefix="k-"))
    yield directory
    shutil.rmtree(directory, ignore_errors=True)


def jpeg() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), "red").save(buffer, "JPEG")
    return base64.b64encode(buffer.getvalue()).decode()


async def fake_robot(name: str, arguments: dict) -> dict:
    return {"text": f"{name} {arguments}", "data": {"ok": True}, "is_error": False,
            "images": [{"camera": "front", "data": jpeg()}]}  # fmt: skip


def run_cells(
    directory: Path, *cells: tuple[str, float], workspace: Path | None = None
) -> list[dict]:
    async def go() -> list[dict]:
        kernel = Kernel(directory, fake_robot, workspace)
        await kernel.start()
        try:
            return [await kernel.run(code, timeout) for code, timeout in cells]
        finally:
            await kernel.close()

    return asyncio.run(go())


def test_cells_persist_and_reach_the_robot(tmp_path: Path) -> None:
    first, second = run_cells(
        tmp_path,
        ("x = 41\nx + 1", 10),
        (
            "r = robot.action_sequence(steps=[1])\nprint(r.data['ok'], r.images['front'].size)\nshow(r)",
            10,
        ),
    )
    assert first["stdout"] == "42\n" and first["error"] is None
    assert second["stdout"] == "True (8, 6)\n"
    assert [image["caption"] for image in second["images"]] == ["front"]


def test_a_timeout_interrupts_the_cell_and_the_kernel_lives_on(tmp_path: Path) -> None:
    stuck, after = run_cells(tmp_path, ("y = 1\nwhile True: pass", 1), ("y", 10))
    assert "CellTimeout" in stuck["error"] and after["stdout"] == "1\n"


def test_the_sandbox_has_no_network_sources_or_home(tmp_path: Path) -> None:
    code = (
        "import socket, os\n"
        "def blocked(f):\n"
        "    try:\n        f(); return 'open'\n"
        "    except OSError:\n        return 'blocked'\n"
        "print(blocked(lambda: socket.create_connection(('127.0.0.1', 8782), 2)))\n"
        f"print(blocked(lambda: open({str(PROJECT_ROOT / 'README.md')!r}).read()))\n"
        "_ = open('scratch.txt', 'w').write('ok')"
    )
    [result] = run_cells(tmp_path, (code, 10))
    assert result["stdout"].splitlines() == ["blocked", "blocked"], result
    assert (tmp_path / "scratch.txt").read_text() == "ok"


def test_the_workspace_is_mounted_writable(tmp_path: Path) -> None:
    workspace, episode = tmp_path / "ws", tmp_path / "episode"
    workspace.mkdir()
    episode.mkdir()
    (workspace / "README.md").write_text("notes")
    [result] = run_cells(
        episode, ("print(open('workspace/README.md').read()); _ = open('workspace/a.py','w').write('A = 1')", 10),
        workspace=workspace,
    )  # fmt: skip
    assert result["stdout"] == "notes\n" and (workspace / "a.py").read_text() == "A = 1"


def test_python_tool_result_and_debrief_refusal(tmp_path: Path) -> None:
    robot = CodeRobotTools(NONE, NONE, "follower", ["front"])
    robot.total_calls, robot.calls_left = 40, lambda: 30

    async def go() -> tuple:
        robot.kernel = Kernel(tmp_path, robot.robot_call)
        await robot.kernel.start()
        try:
            [ok] = await robot.execute([RobotToolCall("1", "python", {"code": "1/0"})])
            [other] = await robot.execute([RobotToolCall("2", "observe", {})])
            robot.debriefing = True
            [refused] = await robot.execute(
                [RobotToolCall("3", "python", {"code": "print(robot.observe())"})]
            )
            return ok, other, refused
        finally:
            await robot.kernel.close()

    error, other, refused = asyncio.run(go())
    assert (
        error.is_error
        and error.text.startswith("[call 10 of 40, 30 left")
        and "ZeroDivisionError" in error.text
    )
    assert other.is_error and "robot.<tool>" in other.text
    assert "The episode is over" in refused.text and [t.name for t in robot.tools] == [
        "python",
        "done",
    ]


def test_the_debrief_hears_only_the_official_result() -> None:
    record = {"success": False, "claimed_success": True, "error": None, "tool_calls": 12,
              "score_detail": "hook 31 mm from target", "metric_mm": 31.0}  # fmt: skip
    message = debrief_message(record)
    assert "failure" in message and "claimed success" in message and "31" not in message
