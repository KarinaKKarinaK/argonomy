"""Cameras the station can't open, read through ffmpeg and shown to the agent anyway.

RUA 0.1.11's macOS capture (nokhwa) panics on some USB cameras, for example one that offers
only raw uyvy422 1920x1080; ffmpeg reads those fine. An `ExternalCamera` keeps one ffmpeg
process running that overwrites a JPEG with the latest frame (atomically, a few times a
second), and `SharedSpaceTools` adds that frame to every observation and every tool result
that carries camera images, under the camera's name.

    EXTRA_CAMERAS="left_wrist=USB Camera"            # macOS: the AVFoundation device name
    EXTRA_CAMERAS="left_wrist=/dev/video2"           # Linux: a V4L2 device
    EXTRA_CAMERA_INPUT="-framerate 5 -video_size 1280x720 -pixel_format uyvy422"  # (default)

Limits: the station doesn't know these cameras. Its leases don't require them (frames that
stop arriving are left out, with no stop of the arms), and preview_pose can't draw on them.
"""

import atexit
import os
import shlex
import subprocess
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

DEFAULT_INPUT = "-framerate 5 -video_size 1280x720 -pixel_format uyvy422"  # 9 MB/s; 1080p30 starved the other USB camera
FRAME_WIDTH = 960  # station wrist frames are 1280x720; smaller costs fewer tokens
FRAMES_PER_SECOND = 5
STALE_SECONDS = 2.0  # older frames are left out rather than shown as current
FIRST_FRAME_SECONDS = 8.0  # ffmpeg opening the device


class ExternalCamera:
    def __init__(self, name: str, device: str, input_options: str = DEFAULT_INPUT) -> None:
        self.name, self.device, self.input_options = name, device, input_options
        self.path = Path(tempfile.mkdtemp(prefix="rua-extcam-")) / f"{name}.jpg"
        self.process: subprocess.Popen[bytes] | None = None
        self.log = self.path.with_suffix(".log")
        self.started = 0.0

    def command(self) -> list[str]:
        source = ["-f", "v4l2"] if self.device.startswith("/dev/") else ["-f", "avfoundation"]
        return [
            "ffmpeg", "-hide_banner", "-loglevel", "error", *source,
            *shlex.split(self.input_options), "-i", self.device,
            "-vf", f"fps={FRAMES_PER_SECOND},scale={FRAME_WIDTH}:-2", "-q:v", "5",
            "-f", "image2", "-update", "1", "-atomic_writing", "1", "-y", str(self.path),
        ]  # fmt: skip

    def start(self) -> None:
        if self.process is not None and self.process.poll() is None:
            return
        # A watchdog shell: ffmpeg also ends when this process dies without running atexit
        # (SIGTERM, SIGKILL), instead of holding the camera open.
        watchdog = (
            'ffmpeg "$@" & f=$!; trap \'kill $f 2>/dev/null; exit\' TERM INT; '
            f"while kill -0 {os.getpid()} 2>/dev/null && kill -0 $f 2>/dev/null; do sleep 1; done; "
            "kill $f 2>/dev/null"
        )
        with open(self.log, "ab") as log:
            self.process = subprocess.Popen(
                ["sh", "-c", watchdog, "sh", *self.command()[1:]],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            )  # fmt: skip
        self.started = time.monotonic()
        atexit.register(self.close)

    def latest(self) -> bytes | None:
        """The newest frame, or None when ffmpeg has none younger than STALE_SECONDS."""
        self.start()
        deadline = self.started + FIRST_FRAME_SECONDS
        while True:
            try:
                age = time.time() - self.path.stat().st_mtime
                if age < STALE_SECONDS:
                    jpeg = self.path.read_bytes()
                    if jpeg[:2] == b"\xff\xd8" and jpeg[-2:] == b"\xff\xd9":
                        return jpeg
            except FileNotFoundError:
                pass
            if time.monotonic() >= deadline or (self.process and self.process.poll() is not None):
                return None
            time.sleep(0.1)

    def error(self) -> str:
        try:
            return self.log.read_text(errors="replace").strip().splitlines()[-1]
        except (FileNotFoundError, IndexError):
            return "no frames yet"

    def close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()


_running: dict[str, ExternalCamera] = {}


def parse(spec: str) -> list[tuple[str, str]]:
    """"left_wrist=USB Camera;front=/dev/video2" -> [(name, device), ...]."""
    pairs = []
    for part in filter(None, (p.strip() for p in spec.split(";"))):
        name, _, device = part.partition("=")
        if not name.strip() or not device.strip():
            raise ValueError(f"EXTRA_CAMERAS entry {part!r} is not name=device")
        pairs.append((name.strip(), device.strip()))
    return pairs


def from_environment(skip: Sequence[str] = ()) -> tuple[ExternalCamera, ...]:
    """The EXTRA_CAMERAS cameras, one ffmpeg each per process (shared across episodes)."""
    options = os.environ.get("EXTRA_CAMERA_INPUT", DEFAULT_INPUT)
    cameras = []
    for name, device in parse(os.environ.get("EXTRA_CAMERAS", "")):
        if name in skip:
            continue  # the station already serves a camera by that name
        if name not in _running:
            _running[name] = ExternalCamera(name, device, options)
        cameras.append(_running[name])
    return tuple(cameras)
