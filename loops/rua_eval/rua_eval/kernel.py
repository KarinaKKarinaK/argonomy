"""The persistent Python kernel of the code-as-policy agents (`agents/code.py`).

It runs sandboxed (no network, no project sources, no home directory; see
`agents/code.py`) and reaches the robot only through the evaluator, over one
Unix socket. Protocol: one JSON object per line.

    evaluator -> kernel  {"op": "exec", "code": ..., "timeout_s": ...}
    kernel -> evaluator  {"op": "robot", "name": ..., "arguments": {...}}   (any number, each answered)
    evaluator -> kernel  {"text", "data", "is_error", "images": [{"camera", "data"}]}
    kernel -> evaluator  {"op": "result", "stdout", "stderr", "error", "images": [{"caption", "data"}]}

Started as `python -I kernel.py --socket PATH`.
"""

import argparse
import ast
import base64
import contextlib
import io
import json
import signal
import socket
import traceback
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

MAX_IMAGES = 6  # per call, as AMP1
MAX_SIDE = 1280  # images are downscaled to this long side before the model sees them


class CellTimeout(Exception):
    pass


class Channel:
    def __init__(self, path: str) -> None:
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(path)
        self.file = self.socket.makefile("rwb")
        self.busy = False  # in a robot call: a timeout waits for its reply
        self.timed_out = False

    def send(self, message: dict) -> None:
        self.file.write(json.dumps(message).encode() + b"\n")
        self.file.flush()

    def receive(self) -> dict | None:
        line = self.file.readline()
        return json.loads(line) if line else None

    def robot(self, name: str, arguments: dict) -> dict:
        self.busy = True
        try:
            self.send({"op": "robot", "name": name, "arguments": arguments})
            reply = self.receive()
        finally:
            self.busy = False
        if reply is None:
            raise ConnectionError("the evaluator closed the kernel")
        if self.timed_out:
            raise CellTimeout(
                "the cell ran past timeout_s; the robot call it was in finished first"
            )
        return reply


class Reply:
    """A robot tool's result: `text` (what the tool says), `data` (its full payload),
    `is_error`, and `images` ({camera: PIL image}, for observe and after motions)."""

    def __init__(self, reply: dict) -> None:
        self.text: str = reply["text"]
        self.data: Any = reply.get("data")
        self.is_error: bool = reply["is_error"]
        self.images = {
            image["camera"]: Image.open(
                io.BytesIO(base64.b64decode(image["data"]))
            ).convert("RGB")
            for image in reply.get("images", [])
        }

    def __repr__(self) -> str:
        return ("ERROR " if self.is_error else "") + self.text


class Robot:
    """`robot.<tool>(**arguments)` runs one robot tool, as the SDK reference lists them."""

    def __init__(self, channel: Channel) -> None:
        self._channel = channel

    def call(self, name: str, **arguments: Any) -> Reply:
        return Reply(self._channel.robot(name, arguments))

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda **arguments: self.call(name, **arguments)


shown: list[dict] = []


def show(x: Any, caption: str | None = None) -> None:
    """Attach images to this call's result: a PIL image, an HxWx3 or HxW array, a
    path, or a Reply (all its camera images). At most MAX_IMAGES per call."""
    if isinstance(x, Reply):
        for camera, image in x.images.items():
            show(image, f"{caption} {camera}" if caption else camera)
        return
    if isinstance(x, (str, Path)):
        image = Image.open(x)
    elif isinstance(x, np.ndarray):
        array = x if x.dtype == np.uint8 else (np.clip(x, 0, 1) * 255).astype(np.uint8)
        image = Image.fromarray(array)
    else:
        image = x
    if len(shown) >= MAX_IMAGES:
        print(
            f"show: at most {MAX_IMAGES} images per call; skipped {caption or 'an image'}"
        )
        return
    image = image.convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)
    shown.append(
        {
            "caption": caption or f"image {len(shown) + 1}",
            "data": base64.b64encode(buffer.getvalue()).decode(),
        }
    )


def run_cell(code: str, namespace: dict) -> None:
    """Run code like a notebook cell: the last expression's value is printed."""
    tree = ast.parse(code, "<cell>")
    last = tree.body[-1] if tree.body else None
    if isinstance(last, ast.Expr):
        tree.body.pop()
    else:
        last = None
    exec(compile(tree, "<cell>", "exec"), namespace)  # noqa: S102 -- running the model's code is the point
    if isinstance(last, ast.Expr):
        value = eval(compile(ast.Expression(last.value), "<cell>", "eval"), namespace)
        if value is not None:
            print(repr(value))


def cell_traceback(error: BaseException) -> str:
    """The traceback from the cell down, without this file's frames."""
    frames = [
        f for f in traceback.extract_tb(error.__traceback__) if f.filename != __file__
    ]
    lines = traceback.format_list(frames) + traceback.format_exception_only(error)
    return "Traceback (most recent call last):\n" + "".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True)
    channel = Channel(parser.parse_args().socket)

    def on_alarm(signum: int, frame: object) -> None:
        del signum, frame
        channel.timed_out = True
        if not channel.busy:
            raise CellTimeout("the cell ran past timeout_s and was interrupted")

    signal.signal(signal.SIGALRM, on_alarm)
    namespace: dict = {
        "__name__": "__main__",
        "robot": Robot(channel),
        "np": np,
        "Image": Image,
        "show": show,
    }
    while (request := channel.receive()) is not None:
        shown.clear()
        stdout, stderr = io.StringIO(), io.StringIO()
        error = None
        channel.timed_out = False
        signal.setitimer(signal.ITIMER_REAL, float(request.get("timeout_s", 120)))
        try:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                run_cell(request["code"], namespace)
        # The model's code may raise anything, SystemExit included.
        except BaseException as exception:  # noqa: BLE001
            error = cell_traceback(exception)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        channel.send({
            "op": "result", "stdout": stdout.getvalue(), "stderr": stderr.getvalue(),
            "error": error, "images": list(shown),
        })  # fmt: skip


if __name__ == "__main__":
    main()
