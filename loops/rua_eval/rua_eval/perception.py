"""Oracle perception: object poses from the simulator, marked camera images.

A stand-in for a calibrated detector. Positions come from the simulator's true
state, but under anonymous ids (o1, o2, ...) in a shuffled order, so names like
"black_nut_0" never reach a model: what an object is still has to be read from
the images. Each object's position is projected into the fixed cameras to draw a
numbered mark, and a sheet of close-up crops is cut from the front view.

Camera poses and intrinsics match so101_sim/mujoco_plant.py (CAMERAS, fovy 55,
640 x 480). On hardware they would come from calibration.
"""

import io
import math
import random
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 640, 480
FOVY_DEGREES = 55.0
# name: (camera position, point it looks at), meters, world frame; as so101_sim.
CAMERAS = {
    "front": ((0.60, 0.0, 0.32), (0.16, 0.0, 0.04)),
    "top": ((0.20, 0.0, 0.75), (0.20, 0.0, 0.0)),
}
PARKED_X = 1.0  # the simulator parks unused objects at x = 2 m
CROP_HALF_PIXELS = 36
CROP_SCALE = 3
MARK_COLOR = (255, 40, 200)  # magenta: unlike the scene's colors
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


@dataclass(frozen=True)
class SeenObject:
    id: str  # anonymous, e.g. "o3"
    name: str  # the simulator's name; never shown to a model
    position: tuple[float, float, float]  # meters
    yaw_degrees: float  # about +Z

    @property
    def position_mm(self) -> list[float]:
        return [round(1000 * v, 1) for v in self.position]

    @property
    def height(self) -> float:
        """Resting height in meters: twice the center height."""
        return 2 * self.position[2]

    def describe(self) -> dict:
        return {"id": self.id, "position_mm": self.position_mm, "yaw_degrees": round(self.yaw_degrees, 1)}


@dataclass(frozen=True)
class Basket:
    center: tuple[float, float]  # meters
    inner_half_size: tuple[float, float]
    wall_height: float

    def contains(self, position: tuple[float, float, float]) -> bool:
        (cx, cy), (hx, hy) = self.center, self.inner_half_size
        x, y, z = position
        return abs(x - cx) < hx and abs(y - cy) < hy and z < self.wall_height

    def describe(self) -> dict:
        return {
            "center_mm": [round(1000 * v, 1) for v in self.center],
            "inner_size_mm": [round(2000 * v, 1) for v in self.inner_half_size],
            "wall_height_mm": round(1000 * self.wall_height, 1),
        }


def yaw_degrees(quaternion: list[float]) -> float:
    """Yaw of a MuJoCo quaternion [w, x, y, z]."""
    w, x, y, z = quaternion
    return math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))


class Perception:
    """Anonymous ids fixed for one episode; positions refreshed from each state."""

    def __init__(self, state: dict, seed: int = 0) -> None:
        names = sorted(n for n, o in state["objects"].items() if o["position"][0] < PARKED_X)
        random.Random(seed).shuffle(names)
        self.ids = {name: f"o{index + 1}" for index, name in enumerate(names)}

    def objects(self, state: dict) -> list[SeenObject]:
        seen = []
        for name, object_id in self.ids.items():
            pose = state["objects"][name]
            seen.append(SeenObject(object_id, name, tuple(pose["position"]), yaw_degrees(pose["quaternion"])))
        return sorted(seen, key=lambda o: int(o.id[1:]))

    @staticmethod
    def basket(state: dict) -> Basket | None:
        basket = state.get("basket")
        if basket is None:
            return None
        return Basket(tuple(basket["center"]), tuple(basket["inner_half_size"]), basket["wall_height"])


def _sub(a: tuple, b: tuple) -> tuple:
    return tuple(p - q for p, q in zip(a, b, strict=True))


def _dot(a: tuple, b: tuple) -> float:
    return sum(p * q for p, q in zip(a, b, strict=True))


def _cross(a: tuple, b: tuple) -> tuple:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: tuple) -> tuple:
    length = math.sqrt(_dot(a, a))
    return tuple(v / length for v in a)


def project(camera: str, point: tuple[float, float, float]) -> tuple[float, float] | None:
    """Pixel (u, v) of a world point in a fixed camera, or None if behind it.

    Same construction as so101_sim's look_at: forward to the target, x = forward x up
    (up = +Z, or +X when looking straight down), y = x x forward.
    """
    position, target = CAMERAS[camera]
    forward = _unit(_sub(target, position))
    up = (1.0, 0.0, 0.0) if abs(forward[2]) > 0.99 else (0.0, 0.0, 1.0)
    x_axis = _unit(_cross(forward, up))
    y_axis = _cross(x_axis, forward)
    offset = _sub(point, position)
    depth = _dot(offset, forward)
    if depth <= 0:
        return None
    focal = (HEIGHT / 2) / math.tan(math.radians(FOVY_DEGREES) / 2)
    return WIDTH / 2 + focal * _dot(offset, x_axis) / depth, HEIGHT / 2 - focal * _dot(offset, y_axis) / depth


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except OSError:
        return ImageFont.load_default()


def _jpeg(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def mark(camera: str, jpeg: bytes, objects: list[SeenObject], highlight: str | None = None) -> bytes:
    """The camera image with a ring and id label at each object; `highlight` is drawn thicker."""
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    draw = ImageDraw.Draw(image)
    font = _font(15)
    for seen in objects:
        pixel = project(camera, seen.position)
        if pixel is None:
            continue
        u, v = pixel
        radius = 14 if camera == "front" else 9
        width = 3 if seen.id == highlight else 2
        draw.ellipse((u - radius, v - radius, u + radius, v + radius), outline=MARK_COLOR, width=width)
        draw.text((u + radius + 2, v - radius - 4), seen.id, fill=MARK_COLOR, font=font, stroke_width=2, stroke_fill=(0, 0, 0))
    return _jpeg(image)


def crop_sheet(jpeg: bytes, objects: list[SeenObject], camera: str = "front") -> bytes:
    """Close-ups of each object from one camera, side by side, each labeled with its id."""
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    side = 2 * CROP_HALF_PIXELS * CROP_SCALE
    sheet = Image.new("RGB", (max(1, len(objects)) * (side + 8), side + 28), (30, 30, 30))
    draw = ImageDraw.Draw(sheet)
    font = _font(18)
    for index, seen in enumerate(objects):
        pixel = project(camera, seen.position)
        if pixel is None:
            continue
        u, v = (round(p) for p in pixel)
        h = CROP_HALF_PIXELS
        crop = image.crop((u - h, v - h, u + h, v + h)).resize((side, side), Image.Resampling.LANCZOS)
        left = index * (side + 8)
        sheet.paste(crop, (left, 26))
        draw.text((left + 4, 2), seen.id, fill=(255, 255, 255), font=font)
    return _jpeg(sheet)
