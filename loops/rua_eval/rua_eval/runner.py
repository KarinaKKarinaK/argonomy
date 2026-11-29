"""Run episodes, score them from physics and write results.

Each run writes run/<time>-<agent>/ with config.json, results.jsonl (one line per
episode), transcripts/<task>-<seed>.jsonl and images/<task>-<seed>-<camera>.jpg
(the final camera views). With record_video, also videos/<task>-<seed>.mp4.
"""

import asyncio
import json
import math
import time
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from hebbian_rua import StationClient
from hebbian_rua.client.contract.station_api import ArmMode
from hebbian_rua.client.station_client import Lease

from rua_eval.agents.base import Agent, AgentResult, Budget, EpisodeContext
from rua_eval.recorder import EpisodeRecorder
from rua_eval.sim import SimControl
from rua_eval.tasks import Task

# Swung to the side and raised: out of both camera views, every joint at least
# 0.25 rad inside its limits. Joint space, so every episode starts identically.
START_JOINTS = [1.4, -1.4, 0.7, 1.3, 0.0]
CAMERA_REFRESH_SECONDS = 0.4  # the simulator renders at 10 Hz
RESET_SPEED_RADIANS = 1.0  # per second, about 57 degrees
RESET_ATTEMPTS = 2  # the second first backs the arm out of contact
# (joint index, radians): slow single-joint moves tried in order. An agent can leave
# the wrist camera mount pressed into the upper arm; which way frees it depends on
# how the arm got there, and the direct path back stays in contact.
ESCAPE_MOVES = [(4, 0.6), (4, -0.6), (3, -0.6), (3, 0.6), (2, -0.4)]
ESCAPE_SPEED_RADIANS = 0.3
RECORD_TAIL_SECONDS = 1.5  # keep the settled end state in the video
DEBRIEF_SECONDS = 600.0  # an agent's debrief after scoring (agents/code.py)


def start_pose_for(arm: str, start_joints: list[float]) -> list[float]:
    """A right arm mirrors the start pose's shoulder pan, so both arms swing outward,
    away from each other, rather than one swinging into the other's half."""
    if arm.startswith("right"):
        return [-start_joints[0], *start_joints[1:]]
    return list(start_joints)


async def hold_where_it_is(station: StationClient, lease: Lease, arm: str) -> None:
    """Real arm, --start-joints current: enable it if needed and end anything left running."""
    if (await station.arm(arm).state()).mode != ArmMode.holding:
        enabled = await station.arm(arm).enable()
        if not enabled.completed:
            raise ResetFailed(f"Could not enable {arm}: {enabled}")
    await lease.stop_arm(arm)


class ResetFailed(RuntimeError):
    """The arm could not be brought to the start pose; later episodes would be invalid."""


async def reset_arm(station: StationClient, lease: Lease, arm: str, start_joints: list[float] = START_JOINTS) -> None:
    """Move to the start pose, slowly: an agent can leave the arm wound up against an
    object or a joint, and a full-speed move from there trips the effort guard."""
    moved = None
    for attempt in range(RESET_ATTEMPTS):
        state = await station.arm(arm).state()
        if state.mode != ArmMode.holding:
            enabled = await station.arm(arm).enable()
            if not enabled.completed:
                raise ResetFailed(f"Could not enable {arm}: {enabled}")
        await lease.stop_arm(arm)  # ends anything an interrupted episode left running
        if attempt > 0:
            await _escape_contact(station, lease, arm)
        moved = await lease.arm(arm).move_to_joints(start_joints, max_joint_speed=RESET_SPEED_RADIANS)
        if moved.completed:
            break
    if moved is None or not moved.completed:
        detail = "no attempt" if moved is None else f"{moved.outcome} {moved.detail}"
        raise ResetFailed(f"Could not reach the start pose: {detail}")
    closed = await lease.arm(arm).set_gripper(0.0)
    if not closed.completed:
        raise ResetFailed(f"Could not close the gripper: {closed.outcome}")


async def _escape_contact(station: StationClient, lease: Lease, arm: str) -> None:
    """Try ESCAPE_MOVES until one completes; the arm then holds clear of the contact."""
    for joint, delta in ESCAPE_MOVES:
        if (await station.arm(arm).state()).mode != ArmMode.holding:
            await station.arm(arm).enable()
        target = list((await station.arm(arm).state()).measured_joints)
        target[joint] += delta
        moved = await lease.arm(arm).move_to_joints(target, max_joint_speed=ESCAPE_SPEED_RADIANS)
        if moved.completed:
            return
    if (await station.arm(arm).state()).mode != ArmMode.holding:
        await station.arm(arm).enable()


async def run_episode(
    *,
    station: StationClient,
    lease: Lease,
    sim: SimControl,
    agent: Agent,
    task: Task,
    seed: int,
    arm: str,
    cameras: list[str],
    budget: Budget,
    model: str | None,
    output: Path,
    record_video: bool = False,
    start_joints: list[float] | str | None = None,
    arms: list[str] | None = None,
    human_role: str | None = None,
    guard: bool = False,
) -> dict:
    setup = task.setup(seed)
    arms = list(arms or [arm])
    if start_joints == "current":  # real arm: start wherever the operator left it
        for each in arms:
            await hold_where_it_is(station, lease, each)
    else:
        if hasattr(sim, "start_joints"):  # the Isaac bench resets its own scene
            start = await sim.start_joints()
        else:
            start = start_joints if isinstance(start_joints, list) else START_JOINTS
            await sim.arrange({})  # nothing left for the arm to catch on its way back
        for each in arms:
            await reset_arm(station, lease, each, start_pose_for(each, start) if len(arms) > 1 else start)
    await sim.arrange(setup.scene)
    await asyncio.sleep(CAMERA_REFRESH_SECONDS)
    name = f"{task.name}-{seed}"
    recorder = EpisodeRecorder(station, cameras, output / "videos" / f"{name}.mp4") if record_video else None
    if recorder is not None:
        await recorder.start()

    started = time.monotonic()
    transcript: list[dict] = []

    def log(event: str, **fields: object) -> None:
        transcript.append({"seconds": round(time.monotonic() - started, 2), "event": event, **fields})

    context = EpisodeContext(
        task=task.name,
        instruction=setup.instruction,
        station=station,
        lease=lease,
        arm=arm,
        cameras=cameras,
        budget=budget,
        model=model,
        log=log,
        sim=sim,
        setup=setup,
        arms=tuple(arms),
        human_role=human_role,
        guard=guard,
    )
    error = None
    try:
        result = await asyncio.wait_for(agent.run(context), budget.max_seconds)
    except TimeoutError:
        result, error = AgentResult(report="time budget exhausted"), "timeout"
    except Exception as exception:  # an agent crash is a failed episode, not a failed run
        result, error = AgentResult(report=str(exception)[:400]), f"{type(exception).__name__}: {exception}"
    duration = time.monotonic() - started
    if error:
        for each in arms:
            await lease.stop_arm(each)
        log("error", error=error)

    if recorder is not None:
        await asyncio.sleep(RECORD_TAIL_SECONDS)
        await recorder.stop()
    state = await sim.state()
    score = task.score(setup, state)
    for camera in cameras:
        frame = await station.camera_jpeg(camera)
        (output / "images" / f"{name}-{camera}.jpg").write_bytes(frame.jpeg)

    record = {
        "agent": agent.name,
        "model": model,
        "task": task.name,
        "seed": seed,
        "success": score.success,
        "metric_mm": None if math.isinf(score.metric) else round(score.metric, 2),
        "score_detail": score.detail,
        "claimed_success": result.claimed_success,
        "false_claim": result.claimed_success is True and not score.success,
        "seconds": round(duration, 1),
        "turns": result.turns,
        "tool_calls": result.tool_calls,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
        "recoveries": result.recoveries,
        "yields": result.yields,
        "arms": arms,
        "human_role": human_role,
        "error": error,
        "report": result.report,
        "instruction": setup.instruction,
    }
    # After scoring, an agent that learns across episodes may be told the official
    # result (only success, how it ended and its calls). The scene is no longer scored.
    debrief = getattr(agent, "debrief", None)
    if debrief is not None:
        log("debrief_start")
        try:
            record.update(await asyncio.wait_for(debrief(context, record), DEBRIEF_SECONDS))
        except Exception as exception:  # noqa: BLE001 -- a failed debrief must not fail the run
            record["debrief_error"] = f"{type(exception).__name__}: {exception}"
            log("error", error=record["debrief_error"])
    with (output / "transcripts" / f"{name}.jsonl").open("w") as file:
        for entry in transcript:
            file.write(json.dumps(entry, default=str) + "\n")
    return record


async def run_benchmark(
    *,
    agent: Agent,
    tasks: list[Task],
    seeds: list[int],
    model: str | None,
    budget: Budget,
    output: Path,
    station_url: str,
    sim_url: str,
    arm: str | None = None,
    cameras: list[str],
    sim: SimControl | None = None,
    record_video: bool = False,
    start_joints: list[float] | str | None = None,
    arms: list[str] | None = None,
    human_role: str | None = None,
    guard: bool = False,
) -> list[dict]:
    arms = list(arms or ([arm] if arm else []))
    if not arms:
        raise ValueError("run_benchmark needs arm or arms")
    (output / "images").mkdir(parents=True)
    (output / "transcripts").mkdir()
    config = {
        "agent": agent.name,
        "model": model,
        "tasks": [t.name for t in tasks],
        "seeds": seeds,
        "budget": asdict(budget),
        "cameras": cameras,
        "record_video": record_video,
        "start_joints": start_joints,
        "arms": arms,
        "human_role": human_role,
        "guard": guard,
    }
    (output / "config.json").write_text(json.dumps(config, indent=2))
    sim = sim or SimControl(sim_url)
    records = []
    async with StationClient(station_url) as station:
        async with station.holding_lease(f"rua_eval {agent.name}", required_cameras=cameras) as lease:
            for task in tasks:
                for seed in seeds:
                    record = await run_episode(
                        station=station,
                        lease=lease,
                        sim=sim,
                        agent=agent,
                        task=task,
                        seed=seed,
                        arm=arms[0],
                        arms=arms,
                        human_role=human_role,
                        guard=guard,
                        cameras=cameras,
                        budget=budget,
                        model=model,
                        output=output,
                        record_video=record_video,
                        start_joints=start_joints,
                    )
                    records.append(record)
                    with (output / "results.jsonl").open("a") as file:
                        file.write(json.dumps(record) + "\n")
                    mark = "PASS" if record["success"] else "fail"
                    print(
                        f"{mark} {task.name:6s} seed {seed:<3d} {record['seconds']:6.1f}s "
                        f"claimed={record['claimed_success']} {record['score_detail']}"
                        + (f" [{record['error']}]" if record["error"] else ""),
                        flush=True,
                    )
    return records


def summarize(records: list[dict]) -> str:
    """One row per agent/model/task: success rate, false claims, error, time, turns."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for record in records:
        groups[(record["agent"], record["model"] or "-", record["task"])].append(record)
    header = f"{'agent':10s} {'model':24s} {'task':6s} {'success':>9s} {'false+':>6s} {'err mm':>7s} {'sec':>6s} {'turns':>5s} {'recov':>5s}"
    lines = [header, "-" * len(header)]
    for (agent, model, task), group in sorted(groups.items()):
        n = len(group)
        wins = sum(r["success"] for r in group)
        false_claims = sum(r["false_claim"] for r in group)
        metrics = [r["metric_mm"] for r in group if r["metric_mm"] is not None]
        error_mm = f"{sum(metrics) / len(metrics):.1f}" if metrics else "-"
        seconds = sum(r["seconds"] for r in group) / n
        turns = sum(r["turns"] for r in group) / n
        recoveries = sum(r.get("recoveries", 0) for r in group) / n
        lines.append(
            f"{agent:10s} {model[:24]:24s} {task:6s} {wins:>3d}/{n:<3d}{100 * wins / n:>3.0f}% "
            f"{false_claims:>6d} {error_mm:>7s} {seconds:>6.1f} {turns:>5.1f} {recoveries:>5.1f}"
        )
    return "\n".join(lines)
