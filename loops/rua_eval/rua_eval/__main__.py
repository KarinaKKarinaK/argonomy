"""Command line: python -m rua_eval {run,summarize,tasks} ..."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from hebbian_rua.client.environment import load_environment
from hebbian_rua.client.station_client import DEFAULT_SERVER

from rua_eval.agents import AGENTS
from rua_eval.agents.base import Budget
from rua_eval.bench import BENCH_CAMERAS, BenchControl, BenchTask
from rua_eval.real import PRIVILEGED_AGENTS, FreeTask, OperatorControl, OperatorTask
from rua_eval.runner import run_benchmark, summarize
from rua_eval.sim import DEFAULT_SIM_CONTROL
from rua_eval.tasks import TASKS, Task

RUN_DIRECTORY = Path(__file__).resolve().parent.parent / "run"


def parse_seeds(text: str) -> list[int]:
    """'0-4' or '1,5,9'."""
    if "-" in text:
        first, last = text.split("-")
        return list(range(int(first), int(last) + 1))
    return [int(seed) for seed in text.split(",")]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m rua_eval", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser(
        "run", help="run an agent on tasks; needs ../so101_sim/run_sim.sh"
    )
    run.add_argument("--agent", choices=sorted(AGENTS), required=True)
    run.add_argument("--model", help="Gemini model ID for LLM agents")
    run.add_argument(
        "--backend", choices=["mujoco", "isaac", "real"], default="mujoco",
        help="isaac: SO-101 Bench in Isaac Lab; real: a physical arm, scenes set and judged by you at the terminal",
    )  # fmt: skip
    run.add_argument(
        "--tasks",
        default=None,
        help=f"comma-separated: {','.join(TASKS)} (mujoco); isaac runs the bench task",
    )
    run.add_argument(
        "--seeds",
        default="0-4",
        help="'0-4' or '1,5,9'; with --backend isaac, val-set rows",
    )
    run.add_argument("--max-turns", type=int, default=Budget.max_turns)
    run.add_argument("--max-seconds", type=float, default=Budget.max_seconds)
    run.add_argument(
        "--camera", action="append", default=None, help="default: front and top; 'none' for no cameras"
    )
    run.add_argument(
        "--record",
        action="store_true",
        help="save videos/<task>-<seed>.mp4: all cameras side by side, real time",
    )
    run.add_argument(
        "--instruction",
        help="real backend: run this free-form task instead of --tasks (you set up and judge it)",
    )
    run.add_argument(
        "--start-joints",
        default=None,
        help="'current' (real arm: no reset move, start where it is) or 5 joint angles in radians, "
        "comma-separated; default: the swung-aside start pose",
    )
    run.add_argument(
        "--arm", default="follower",
        help="the arm to control, or several comma-separated (left,right) for a two-arm station",
    )  # fmt: skip
    run.add_argument(
        "--human-role", choices=["collaborator", "coworker", "supervisor"], default=None,
        help="a person shares the workspace (HABIT's roles): adds role rules and wait_for_human",
    )  # fmt: skip
    run.add_argument(
        "--guard", action=argparse.BooleanOptionalAction, default=None,
        help="stop every arm while a person is near the robot (default: on for coworker); "
        "GUARD_CAMERA and GUARD_MODEL pick the camera and the detector model",
    )  # fmt: skip
    run.add_argument("--server", default=DEFAULT_SERVER)
    run.add_argument(
        "--sim-control", default=DEFAULT_SIM_CONTROL
    )  # same port for both backends

    summary = commands.add_parser("summarize", help="compare finished runs")
    summary.add_argument(
        "runs", nargs="*", type=Path, help="run directories (default: all)"
    )

    commands.add_parser("tasks", help="list tasks")
    arguments = parser.parse_args()

    if arguments.command == "tasks":
        for task in TASKS.values():
            print(f"{task.name:6s} {task.difficulty:6s} {task.description}")
            print(f"       e.g. {task.setup(0).instruction}\n")
        return

    if arguments.command == "summarize":
        runs = arguments.runs or sorted(
            p for p in RUN_DIRECTORY.glob("*") if p.is_dir()
        )
        records = [
            json.loads(line)
            for run_dir in runs
            if (run_dir / "results.jsonl").exists()
            for line in (run_dir / "results.jsonl").read_text().splitlines()
        ]
        print(summarize(records) if records else "No results yet.")
        return

    load_environment()  # GEMINI_API_KEY from ../.env
    isaac, real = arguments.backend == "isaac", arguments.backend == "real"
    if real and arguments.agent in PRIVILEGED_AGENTS:
        parser.error(
            f"{arguments.agent} reads the simulator's true state; it cannot run on a real robot"
        )
    if arguments.instruction and not real:
        parser.error("--instruction needs --backend real: only an operator can judge a free-form task")
    tasks: list[Task] = (
        [BenchTask(arguments.sim_control)]
        if isaac
        else [FreeTask(arguments.instruction)]
        if arguments.instruction
        else [TASKS[name] for name in (arguments.tasks or ",".join(TASKS)).split(",")]
    )
    start_joints = arguments.start_joints
    if start_joints not in (None, "current"):
        start_joints = [float(value) for value in start_joints.split(",")]
        if len(start_joints) != 5:
            parser.error("--start-joints takes 'current' or 5 comma-separated angles")
    if real:
        tasks = [OperatorTask(task) for task in tasks]
    agent = AGENTS[arguments.agent](arguments.model)
    label = arguments.agent + (f"-{arguments.model}" if arguments.model else "")
    output = (
        RUN_DIRECTORY / f"{time.strftime('%Y%m%d-%H%M%S')}-{label.replace('/', '_')}"
    )
    records = asyncio.run(
        run_benchmark(
            agent=agent,
            tasks=tasks,
            seeds=parse_seeds(arguments.seeds),
            model=arguments.model,
            budget=Budget(arguments.max_turns, arguments.max_seconds),
            output=output,
            station_url=arguments.server,
            sim_url=arguments.sim_control,
            arms=[arm for arm in arguments.arm.split(",") if arm],
            human_role=arguments.human_role,
            guard=arguments.guard if arguments.guard is not None else arguments.human_role == "coworker",
            # --camera none: no cameras (RUA's no-physics stand-in arm has none)
            cameras=[]
            if arguments.camera == ["none"]
            else arguments.camera or (BENCH_CAMERAS if isaac else ["front", "top"]),
            sim=BenchControl(arguments.sim_control)
            if isaac
            else OperatorControl()
            if real
            else None,
            record_video=arguments.record,
            start_joints=start_joints,
        )
    )
    print("\n" + summarize(records) + f"\n\nResults: {output}")


if __name__ == "__main__":
    main()
