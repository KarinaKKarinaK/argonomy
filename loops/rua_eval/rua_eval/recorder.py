"""Record an episode's cameras as one video, the views side by side.

Frames come from the station's camera API (the path agents use) at a fixed rate,
so the video runs in real time: an agent's thinking shows as a still arm. Each
camera streams JPEGs into its own ffmpeg process; on stop, the camera files are
stacked into <name>.mp4 and removed. Needs ffmpeg on PATH.
"""

import asyncio
import contextlib
import shutil
import time
from pathlib import Path

from hebbian_rua import StationClient

FPS = 10  # the simulator renders at 10 Hz
HEIGHT = 480


class EpisodeRecorder:
    def __init__(self, station: StationClient, cameras: list[str], path: Path, fps: int = FPS) -> None:
        if shutil.which("ffmpeg") is None:
            raise RuntimeError("Recording needs ffmpeg on PATH")
        self.station, self.cameras, self.path, self.fps = station, cameras, path, fps
        self.parts = {camera: path.with_name(f"{path.stem}-{camera}.mp4") for camera in cameras}
        self.encoders: dict[str, asyncio.subprocess.Process] = {}
        self.loop: asyncio.Task | None = None

    async def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for camera, part in self.parts.items():
            self.encoders[camera] = await asyncio.create_subprocess_exec(
                *("ffmpeg", "-loglevel", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg"),
                *("-framerate", str(self.fps), "-i", "-", "-vf", f"scale=-2:{HEIGHT}"),
                *("-c:v", "libx264", "-pix_fmt", "yuv420p", str(part)),
                stdin=asyncio.subprocess.PIPE,
            )
        self.loop = asyncio.create_task(self._capture())

    async def _capture(self) -> None:
        """One frame per camera per tick; a failed fetch repeats the last frame, keeping time."""
        last: dict[str, bytes] = {}
        period = 1.0 / self.fps
        next_tick = time.monotonic()
        while True:
            for camera in self.cameras:
                with contextlib.suppress(Exception):
                    last[camera] = (await self.station.camera_jpeg(camera)).jpeg
                stdin = self.encoders[camera].stdin
                if camera in last and stdin is not None:
                    stdin.write(last[camera])
                    await stdin.drain()
            next_tick += period
            await asyncio.sleep(max(0.0, next_tick - time.monotonic()))

    async def stop(self) -> Path | None:
        """Finish the camera files and stack them; returns the video, or None if nothing was captured."""
        if self.loop is not None:
            self.loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.loop
        for encoder in self.encoders.values():
            if encoder.stdin is not None:
                encoder.stdin.close()
            await encoder.wait()
        parts = [part for part in self.parts.values() if part.exists() and part.stat().st_size > 0]
        if not parts:
            return None
        if len(parts) == 1:
            parts[0].rename(self.path)
            return self.path
        inputs = [argument for part in parts for argument in ("-i", str(part))]
        stack = await asyncio.create_subprocess_exec(
            *("ffmpeg", "-loglevel", "error", "-y", *inputs),
            *("-filter_complex", f"hstack=inputs={len(parts)}", "-c:v", "libx264", "-pix_fmt", "yuv420p"),
            str(self.path),
        )
        if await stack.wait() != 0:
            return None  # keep the camera files
        for part in parts:
            part.unlink()
        return self.path
