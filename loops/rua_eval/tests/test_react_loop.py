"""The Gemini loop and episode scoring, with a scripted fake model.

Needs a running simulation (../so101_sim/run_sim.sh); skipped otherwise. No API
key is used: the fake client returns canned Gemini responses.
"""

import asyncio
import json
import urllib.request
from pathlib import Path

import pytest

from rua_eval.agents.base import Budget
from rua_eval.agents.react import ReactAgent
from rua_eval.runner import run_benchmark
from rua_eval.sim import DEFAULT_SIM_CONTROL
from rua_eval.tasks import TASKS
from tests.fakes import FakeGemini, images_in, model_turn


def simulation_running() -> bool:
    try:
        urllib.request.urlopen(DEFAULT_SIM_CONTROL + "/state", timeout=2)
        return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not simulation_running(), reason="simulation not running")


def run_touch(fake: FakeGemini, output: Path) -> dict:
    agent = ReactAgent("fake-model", client_factory=lambda: fake)
    [record] = asyncio.run(
        run_benchmark(
            agent=agent,
            tasks=[TASKS["touch"]],
            seeds=[0],
            model="fake-model",
            budget=Budget(max_turns=5, max_seconds=60),
            output=output,
            station_url="http://127.0.0.1:8792",
            sim_url=DEFAULT_SIM_CONTROL,
            arm="follower",
            cameras=["front", "top"],
        )
    )
    return record


def test_observe_then_honest_failure(tmp_path: Path) -> None:
    fake = FakeGemini(
        [model_turn("observe", {}), model_turn("finish", {"success": False, "report": "gave up"})]
    )
    record = run_touch(fake, tmp_path / "run")
    assert (record["turns"], record["tool_calls"], record["input_tokens"]) == (2, 2, 200)
    assert record["claimed_success"] is False and not record["success"] and not record["false_claim"]
    assert images_in(fake.requests[0]) == 2  # the model saw both cameras before acting
    transcript = (tmp_path / "run" / "transcripts" / "touch-0.jsonl").read_text().splitlines()
    assert [json.loads(line)["event"] for line in transcript] == ["turn", "turn"]


def test_claiming_success_without_doing_the_task_is_a_false_claim(tmp_path: Path) -> None:
    fake = FakeGemini([model_turn("finish", {"success": True, "report": "done!"})])
    record = run_touch(fake, tmp_path / "run")
    assert record["claimed_success"] is True and not record["success"] and record["false_claim"]
