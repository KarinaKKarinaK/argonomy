"""Two arms and a person in the workspace: the HABIT-style layer every Gemini agent shares.

HABIT (habit-dataset.github.io) records two arms working with a person present in every
episode, in three roles. This module gives RUA agents the same setting without training:

- **Two arms.** `for_arms` switches `action_sequence` to RUA's named-arm scope, so one step
  moves `left` and `right` together, planned and clearance-checked as a pair. RUA's
  `preview_pose` previews only the tools' selected arm; `SharedSpaceTools` adds an `arm`
  argument and routes each preview to that arm.
- **Waiting for the person.** `wait_for_human` watches the cameras and returns when the scene
  changes (a gesture, a handover offer) or, with a guard, once no person is near the robot.
  Without it a loop can only re-observe, one model call per look.
- **Yielding.** With a `HumanGuard`, every motion runs alongside a detector that checks a
  camera about twice a second; when a person reaches into the robot's space, every arm is
  stopped and the tool result says why, so the agent waits and re-plans.
- **Role rules.** `ROLE_RULES` follows HABIT's collection protocol for its three roles
  (collaborator, coworker, supervisor): act only on what the cameras show, retract rather
  than contest the space, and take cues from vision alone.

The guard is a model call per check (`GeminiPersonDetector`). Measured on the hackathon
models, one check takes 3-5 s; several overlap so a verdict arrives about every 0.8 s, but
each is a few seconds old when it lands. Keep moves slow near people. It is no safety device:
the SO-101's low force, a person's own attention and a hand on the power switch are.
"""

import asyncio
import io
import json
import os
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from hebbian_rua import (
    ActionSequenceTool,
    NamedArmSequence,
    RobotToolCall,
    RobotToolResult,
    RobotTools,
    RobotToolSpec,
)
from hebbian_rua.client.llm.robot_tools import CallWrapper, CapturedObservation

from rua_eval import external_cameras
from rua_eval.external_cameras import ExternalCamera

ROLES = ("collaborator", "coworker", "supervisor")

# Tools that move an arm: the guard watches while these run.
MOTION_TOOLS = frozenset({"action_sequence", "move_arms", "set_arm_gripper", "rehome"})

WAIT_TOOL = "wait_for_human"
WATCH_PERIOD_SECONDS = 0.3
MOTION_THRESHOLD = 6.0  # mean absolute grey-level change (0-255) of a 64x48 thumbnail
SETTLE_SECONDS = 0.9  # after a change, the scene must hold still this long ("the cue is shown")
GUARD_PERIOD_SECONDS = 0.8  # a new check starts this often during a move
GUARD_IN_FLIGHT = 4  # checks running at once: each takes about 3-5 s with Gemini (measured)
GUARD_IMAGE_PIXELS = 384  # long side sent to the detector; smaller uploads answer sooner
DEFAULT_GUARD_MODEL = "gemini-4-hydrogen"  # the quickest of the hackathon models, about 3 s per check


def for_arms(arms: Sequence[str]) -> Callable[[tuple[Any, ...]], Iterable[Any]]:
    """A `map_tools` transform: action_sequence steps name each arm (`{"arms": {...}}`)."""
    scope = NamedArmSequence(tuple(arms))

    def transform(capabilities: tuple[Any, ...]) -> tuple[Any, ...]:
        return tuple(
            replace(tool, scope=scope) if isinstance(tool, ActionSequenceTool) else tool
            for tool in capabilities
        )

    return transform


def arm_notes(arms: Sequence[str]) -> str:
    """Prompt notes for a two-arm station, from tests on RUA 0.1.11's station: both arms' goals in
    one step run together; a step with an arm goal and a gripper, or with two grippers, is refused
    ("Use separate steps for grouped arm motion and each jaw movement"; two grippers once passed,
    then were refused for a Gemini plan). Two action_sequence calls in one reply run in parallel
    (RobotTools.execute gathers them), which is how both grippers close at the same moment."""
    if len(arms) < 2:
        return ""
    names = ", ".join(arms)
    return (
        f"\n\nTwo-arm setup: you control {len(arms)} SO-101 arms ({names}) that share one world "
        "frame (+X forward, +Y left, +Z up); each arm's state gives its shoulder_pan_axis_position_mm. "
        "In action_sequence every step has an `arms` map naming the arms that move in it, and the "
        "arms named in one step move AT THE SAME TIME (the station plans them together and checks "
        "they keep clear of each other). An arm not named in a step holds still. "
        "Rules: a step may move several arms' goals together, but a gripper must be the only thing "
        "in its step (no arm goal, no other gripper). Waypoints and timing need a single-arm step. "
        "preview_pose takes `arm`.\n"
        "Doing things simultaneously: action_sequence calls made in the SAME reply run in parallel. "
        "When both arms do the same kind of subtask (for example each grasps an object), first find "
        "both targets (observe, and preview both poses), then for each phase: arm moves as ONE "
        "action_sequence step naming both arms (both above their objects; both descend; both lift), "
        "and gripper changes as TWO action_sequence calls in the same reply, one per arm (both "
        "open; both close), so both grasps happen at the same moment. Split the arms in time only "
        "when one must wait for the other (a handover) or when a step for one arm was refused."
    )


ROLE_RULES = {
    "collaborator": (
        "A person works WITH you on one shared goal (for example handing objects over or "
        "holding something together). Take turns: start a subtask only after you have SEEN "
        "in the cameras that the person finished the step before it; never act from memory "
        "of the plan or from a guess at their timing. Their speed varies, so use "
        f"{WAIT_TOOL} instead of moving early. In a handover, move to the meeting point, "
        "open or close the gripper only when the object is clearly in or between both "
        "hands, and let go only once their grip is visible."
    ),
    "coworker": (
        "A person works BESIDE you on a separate task and shares only the workspace. Their "
        "safety comes first: never move toward their hands or what they hold. If they reach "
        "into your path, retract and wait; do not try to finish your move first. A move "
        "may be stopped for you when a person comes close (the result says 'yielded'): "
        f"then call {WAIT_TOOL} with until='clear' and re-plan from a fresh view."
    ),
    "supervisor": (
        "A person directs you with gestures or demonstrations, not words: the instruction "
        "names the kind of task, and the person shows which object or place (for example by "
        "pointing at it or tapping it). Do not act until you have seen the cue: call "
        f"{WAIT_TOOL} until the person gestures, then say which object or place they "
        "indicated and act on exactly that. If the cue is ambiguous, wait for another."
    ),
}


def role_notes(role: str | None) -> str:
    if not role:
        return ""
    return (
        "\n\nA person shares the workspace in this episode; the cameras show them. "
        + ROLE_RULES[role]
    )


class PersonCheck(BaseModel):
    # No extra="forbid": Gemini's response_schema refuses additionalProperties.
    person_near_robot: bool = Field(
        description="True if any part of a person (hand, arm, held object) is inside or "
        "reaching into the robot arms' working area or within a hand's width of an arm."
    )
    why: str = Field(description="A few words: what is where.")


class PersonDetector(Protocol):
    async def check(self, jpeg: bytes) -> PersonCheck: ...


DETECT_PROMPT = (
    "This is a camera on a robot workcell with two small robot arms on a table. Is any part "
    "of a person (hand, arm, or an object they hold) inside the arms' working area on the "
    "table or close to touching an arm? A person standing back from the table does not count."
)


class GeminiPersonDetector:
    """One structured Gemini call per check. GUARD_MODEL picks a faster model if you have one."""

    def __init__(self, model: str, client_factory: Callable[[], Any] | None = None) -> None:
        self.model = model
        self.client_factory = client_factory

    async def check(self, jpeg: bytes) -> PersonCheck:
        from google import genai
        from google.genai import types

        client = self.client_factory() if self.client_factory else genai.Client().aio
        image = Image.open(io.BytesIO(jpeg))
        image.thumbnail((GUARD_IMAGE_PIXELS, GUARD_IMAGE_PIXELS))
        small = io.BytesIO()
        image.convert("RGB").save(small, "JPEG", quality=80)
        response = await client.models.generate_content(
            model=self.model,
            contents=[types.Part.from_bytes(data=small.getvalue(), mime_type="image/jpeg"), DETECT_PROMPT],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=PersonCheck,
                thinking_config=types.ThinkingConfig(thinking_level="LOW"),
            ),
        )
        return PersonCheck.model_validate(json.loads(response.text or "{}"))


@dataclass
class HumanGuard:
    """Stops every arm while a person is near the robot, during motion tool calls."""

    detector: PersonDetector
    camera: str
    period_seconds: float = GUARD_PERIOD_SECONDS
    failures: int = 0
    last_error: str = ""

    async def person_near(self, station: Any) -> PersonCheck | None:
        """None when the check failed; failures and last_error say why, so it is never silent."""
        try:
            frame = await station.camera_jpeg(self.camera)
            return await self.detector.check(frame.jpeg)
        except Exception as error:  # noqa: BLE001 -- a failed check must not stop the episode
            self.failures += 1
            self.last_error = f"{type(error).__name__}: {str(error)[:200]}"
            return None


def thumbnail(jpeg: bytes) -> np.ndarray:
    image = Image.open(io.BytesIO(jpeg)).convert("L").resize((64, 48))
    return np.asarray(image, dtype=np.float32)


class WaitArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    until: str = Field(
        "change",
        description="'change': return once the scene changes and then holds still (a gesture "
        "shown, an object offered or put down). 'clear': return once no person is near the "
        "robot (needs the guard; otherwise the same as 'change').",
        pattern="^(change|clear)$",
    )
    max_seconds: float = Field(10.0, ge=1.0, le=30.0, description="Give up after this long.")
    reason: str = Field("", description="What you are waiting for, in a few words.")


WAIT_SPEC = RobotToolSpec(
    name=WAIT_TOOL,
    description=(
        "Wait without moving while watching the cameras, for the person to act. Returns early "
        "when the scene changes and settles (until='change') or when no person is near the "
        "robot (until='clear'); a fresh observation follows. Cheaper than observing repeatedly."
    ),
    parameters_schema=WaitArguments.model_json_schema(),
)


class SharedSpaceTools(RobotTools):
    """RobotTools for two arms and a person: per-arm previews, wait_for_human and the guard.

    With the defaults (one arm, no role, no guard) it behaves exactly like RobotTools.
    """

    arms: tuple[str, ...] = ()
    role: str | None = None
    guard: HumanGuard | None = None
    external: tuple[ExternalCamera, ...] = ()  # cameras the station can't open (EXTRA_CAMERAS)
    yields = 0  # moves stopped for a person, for the episode's record
    clock: Callable[[], float] = staticmethod(time.monotonic)
    sleep: Callable[[float], Any] = staticmethod(asyncio.sleep)

    def share_space(
        self,
        arms: Sequence[str],
        role: str | None = None,
        guard: HumanGuard | None = None,
        external: Sequence[ExternalCamera] | None = None,
    ) -> "SharedSpaceTools":
        """Configure in place and return a view with the named-arm scope when there are 2+ arms.

        `external` defaults to the EXTRA_CAMERAS cameras (rua_eval/external_cameras.py)."""
        if role is not None and role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        self.arms, self.role, self.guard = tuple(arms) or (self.arm,), role, guard
        self.external = tuple(
            external_cameras.from_environment(skip=self.cameras or ()) if external is None else external
        )
        return self.map_tools(for_arms(self.arms)) if len(self.arms) > 1 else self

    @property
    def two_arms(self) -> bool:
        return len(self.arms) > 1

    def shared_space_notes(self) -> str:
        return arm_notes(self.arms) + role_notes(self.role) + self.external_notes()

    def external_notes(self) -> str:
        if not self.external:
            return ""
        names = ", ".join(c.name for c in self.external)
        return (
            f"\nExtra cameras: {names}. Their frames come with every observation like the others "
            "(the name says where each is mounted, e.g. left_wrist is on the left arm's gripper), "
            "but preview_pose can't draw on them."
        )

    async def _external_frames(self) -> dict[str, bytes]:
        frames = await asyncio.gather(*(asyncio.to_thread(c.latest) for c in self.external))
        return {c.name: f for c, f in zip(self.external, frames, strict=True) if f is not None}

    async def capture(self, note: str = "", extra_lines: Sequence[str] = (), **options: Any) -> CapturedObservation:
        captured = await super().capture(note, extra_lines, **options)
        if not self.external:
            return captured
        observation = captured.observation
        frames = await self._external_frames()
        missing = [c.name for c in self.external if c.name not in frames]
        text = observation.text
        if missing:
            text += f"\n(no current frame from {', '.join(missing)})"
        return replace(
            captured,
            observation=replace(observation, text=text, cameras={**observation.cameras, **frames}),
        )

    @property
    def tools(self) -> list[RobotToolSpec]:
        tools = super().tools
        if self.two_arms:
            tools = [self._with_arm_argument(t) if t.name == "preview_pose" else t for t in tools]
        if self.role is not None or self.guard is not None:
            tools = [*tools, WAIT_SPEC]
        return tools

    def _with_arm_argument(self, spec: RobotToolSpec) -> RobotToolSpec:
        schema = dict(spec.parameters_schema)
        schema["properties"] = {
            "arm": {"type": "string", "enum": list(self.arms), "description": "Which arm to preview."},
            **schema.get("properties", {}),
        }
        schema["required"] = ["arm", *schema.get("required", [])]
        return RobotToolSpec(spec.name, spec.description + " Name the arm.", schema)

    def _arm_view(self, arm: str) -> RobotTools:
        """Plain single-arm tools for `arm`, sharing this connection and lease."""
        views = self.__dict__.setdefault("_arm_views", {})
        if arm not in views:
            views[arm] = RobotTools(self.station, self.lease, arm)
        return views[arm]

    async def execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None = None,
        *,
        expected_revision: int | None = None,
        expected_revisions: Mapping[str, int] | None = None,
    ) -> list[RobotToolResult]:
        results = await self._execute(calls, wrap, expected_revision, expected_revisions)
        results = self._nudge_when_idle(calls, results)
        results = await self._retry_camera_refusals(calls, results, wrap, expected_revision, expected_revisions)
        if self.external and any(r.cameras for r in results):
            frames = await self._external_frames()
            results = [replace(r, cameras={**r.cameras, **frames}) if r.cameras else r for r in results]
        return results

    def _nudge_when_idle(
        self, calls: Sequence[RobotToolCall], results: list[RobotToolResult]
    ) -> list[RobotToolResult]:
        """After IDLE_NUDGE_CALLS batches with no motion, tell the model to act (it over-plans:
        previews and observes for minutes on the real arm without moving)."""
        if any(c.name in MOTION_TOOLS for c in calls):
            self.idle_batches = 0
            return results
        self.idle_batches = getattr(self, "idle_batches", 0) + 1
        if self.idle_batches < IDLE_NUDGE_CALLS or not results:
            return results
        note = (
            f"\n\nNOTE: {self.idle_batches} tool calls in a row without moving an arm. Stop "
            "previewing and re-checking: send the next action_sequence now, and correct from what "
            "the cameras show afterwards."
        )
        return [*results[:-1], replace(results[-1], text=results[-1].text + note)]

    async def _retry_camera_refusals(
        self,
        calls: Sequence[RobotToolCall],
        results: list[RobotToolResult],
        wrap: CallWrapper | None,
        expected_revision: int | None,
        expected_revisions: Mapping[str, int] | None,
    ) -> list[RobotToolResult]:
        """Re-send calls the station refused for a missing camera frame, for CAMERA_WAIT_SECONDS.

        The station refuses such a call before moving (HTTP 409 "Required camera ... is
        unavailable. Motion resumes when it gives a fresh frame"), so re-sending it is safe; a
        USB or phone camera that stalls for a second would otherwise end the episode."""
        deadline = self.clock() + CAMERA_WAIT_SECONDS
        while self.clock() < deadline:
            refused = [i for i, r in enumerate(results) if camera_refusal(r)]
            if not refused:
                return results
            await self.sleep(CAMERA_RETRY_SECONDS)
            again = await self._execute(
                [calls[i] for i in refused], wrap, expected_revision, expected_revisions
            )
            for i, result in zip(refused, again, strict=True):
                results[i] = result
        note = f"(a required camera gave no frame for {CAMERA_WAIT_SECONDS:.0f} s; nothing moved) "
        return [replace(r, text=note + r.text) if camera_refusal(r) else r for r in results]

    async def _execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None,
        expected_revision: int | None,
        expected_revisions: Mapping[str, int] | None,
    ) -> list[RobotToolResult]:
        local = [c for c in calls if c.name == WAIT_TOOL or (self.two_arms and c.name == "preview_pose")]
        if not local:
            return await self._guarded(calls, wrap, expected_revision, expected_revisions)
        if len(local) != len(calls) and any(c.name == WAIT_TOOL for c in calls):
            text = f"Call {WAIT_TOOL} alone; this batch was not executed."
            return [RobotToolResult(c, text, is_error=True, data=text) for c in calls]
        results: dict[str, RobotToolResult] = {}
        rest = [c for c in calls if c not in local]
        if rest:
            for result in await self._guarded(rest, wrap, expected_revision, expected_revisions):
                results[result.call.call_id] = result
        for call in local:
            results[call.call_id] = (
                await self._wait(call) if call.name == WAIT_TOOL else await self._preview(call, wrap)
            )
        return [results[c.call_id] for c in calls]

    async def _preview(self, call: RobotToolCall, wrap: CallWrapper | None) -> RobotToolResult:
        arguments = dict(call.arguments or {})
        arm = arguments.pop("arm", None)
        if arm not in self.arms:
            text = f"preview_pose needs arm, one of {list(self.arms)}."
            return RobotToolResult(call, text, is_error=True, data=text)
        inner = RobotToolCall(call.call_id, call.name, arguments)
        [result] = await self._arm_view(arm).execute([inner], wrap)
        return replace(result, call=call)

    async def _guarded(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None,
        expected_revision: int | None,
        expected_revisions: Mapping[str, int] | None,
    ) -> list[RobotToolResult]:
        run = super().execute(
            calls, wrap, expected_revision=expected_revision, expected_revisions=expected_revisions
        )
        if self.guard is None or not any(c.name in MOTION_TOOLS for c in calls):
            return await run
        moving = asyncio.ensure_future(run)
        reason: str | None = None
        failures_before = self.guard.failures
        checks: set[asyncio.Future] = set()
        next_check = 0.0
        try:
            while not moving.done() and reason is None:
                now = asyncio.get_running_loop().time()
                if now >= next_check and len(checks) < GUARD_IN_FLIGHT:
                    checks.add(asyncio.ensure_future(self.guard.person_near(self.station)))
                    next_check = now + self.guard.period_seconds
                wait = max(0.0, next_check - asyncio.get_running_loop().time())
                done, _ = await asyncio.wait(
                    {moving, *checks}, timeout=wait, return_when=asyncio.FIRST_COMPLETED
                )
                for finished in done & checks:
                    checks.discard(finished)
                    check = finished.result()
                    if check is not None and check.person_near_robot and not moving.done():
                        reason = check.why or "a person is near the robot"
                if reason is not None:
                    for arm in self.arms or (self.arm,):
                        try:
                            await self.lease.stop_arm(arm)
                        except Exception:  # noqa: BLE001 -- stop the others regardless
                            pass
        finally:
            for pending in checks:
                pending.cancel()
        results = await moving
        failed = self.guard.failures - failures_before
        if failed:  # say so: an agent (and the transcript) must not assume it was watched
            warning = (
                f"WARNING: the human guard could not check the {self.guard.camera} camera "
                f"{failed} time(s) during this move ({self.guard.last_error}); nobody was watching "
                "for a person then."
            )
            results = [
                replace(r, text=f"{warning}\n{r.text}") if c.name in MOTION_TOOLS else r
                for c, r in zip(calls, results, strict=True)
            ]
        if reason is None:
            return results
        self.yields += 1
        note = (
            f"YIELDED: every arm was stopped because a person came near the robot ({reason}). "
            f"Do not resume this move yet: call {WAIT_TOOL} with until='clear', then re-plan "
            "from a fresh view."
        )
        return [
            replace(r, text=f"{note}\n{r.text}") if c.name in MOTION_TOOLS else r
            for c, r in zip(calls, results, strict=True)
        ]

    async def _wait(self, call: RobotToolCall) -> RobotToolResult:
        try:
            arguments = WaitArguments.model_validate(call.arguments or {})
        except ValueError as error:
            return RobotToolResult(call, str(error), is_error=True, data=str(error))
        started = self.clock()
        deadline = started + arguments.max_seconds
        if arguments.until == "clear" and self.guard is not None:
            while self.clock() < deadline:
                check = await self.guard.person_near(self.station)
                if check is not None and not check.person_near_robot:
                    return self._waited(call, f"clear after {self.clock() - started:.1f} s ({check.why})")
                await self.sleep(self.guard.period_seconds)
            return self._waited(call, f"still not clear after {arguments.max_seconds:.0f} s")
        cameras = list(self.cameras)
        if not cameras:
            await self.sleep(arguments.max_seconds)
            return self._waited(call, f"waited {arguments.max_seconds:.0f} s (no cameras to watch)")
        reference = {c: thumbnail((await self.station.camera_jpeg(c)).jpeg) for c in cameras}
        changed_at: float | None = None
        previous = reference
        while self.clock() < deadline:
            await self.sleep(WATCH_PERIOD_SECONDS)
            frames = {c: thumbnail((await self.station.camera_jpeg(c)).jpeg) for c in cameras}
            moved = {c: float(np.abs(frames[c] - reference[c]).mean()) for c in cameras}
            still = all(float(np.abs(frames[c] - previous[c]).mean()) < MOTION_THRESHOLD for c in cameras)
            previous = frames
            camera, change = max(moved.items(), key=lambda item: item[1])
            if change >= MOTION_THRESHOLD and changed_at is None:
                changed_at = self.clock()
            if changed_at is not None and still and self.clock() - changed_at >= SETTLE_SECONDS:
                return self._waited(
                    call, f"the scene changed after {changed_at - started:.1f} s and settled ({camera} camera)"
                )
        if changed_at is not None:
            return self._waited(call, f"the scene was still changing after {arguments.max_seconds:.0f} s")
        return self._waited(call, f"no change in {arguments.max_seconds:.0f} s")

    @staticmethod
    def _waited(call: RobotToolCall, text: str) -> RobotToolResult:
        return RobotToolResult(call, text, is_error=False, data={"waited": text})


IDLE_NUDGE_CALLS = 2  # batches without motion before the nudge
CAMERA_WAIT_SECONDS = 15.0
CAMERA_RETRY_SECONDS = 1.0


def camera_refusal(result: RobotToolResult) -> bool:
    """The station refused the call because a required camera has no fresh frame."""
    return result.is_error and "Required camera" in result.text and "unavailable" in result.text


def guard_from_environment(cameras: Sequence[str], model: str | None, enabled: bool) -> HumanGuard | None:
    """The guard when enabled and a camera is available: GUARD_CAMERA, else a phone, else front, else the first."""
    if not enabled or not cameras:
        return None
    # A phone's exo view (phone_<label>) sees the person best; then a front camera; then any.
    phones = [c for c in cameras if c.startswith("phone_")]
    camera = os.environ.get("GUARD_CAMERA") or (phones[0] if phones else "front" if "front" in cameras else cameras[0])
    detector_model = os.environ.get("GUARD_MODEL") or DEFAULT_GUARD_MODEL
    del model  # the agent's model is usually slower; GUARD_MODEL overrides the default
    return HumanGuard(GeminiPersonDetector(detector_model), camera)
