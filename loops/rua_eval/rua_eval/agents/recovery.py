"""Variants that can clear a protective trip themselves: the `recover` tool.

After the station's effort guard trips, it refuses motion until the check stops
failing. If the arm stays loaded (say, the gripper still squeezing with a jaw
jammed against a wall), that never happens, and opening the gripper is itself a
refused command, so the episode is over. `recover` breaks the deadlock: torque
off for an instant, then on again holding wherever the arm settled, which drops
every load including the gripper's. The arm sags a few millimeters meanwhile.

Uses are capped per episode and counted in the results, so an agent that keeps
tripping still scores worse than one that doesn't.
"""

import asyncio
import json
import math
from collections.abc import Mapping, Sequence

from hebbian_rua import RobotToolCall, RobotToolResult, RobotToolSpec, StationClient
from hebbian_rua.client.contract.station_api import ArmMode
from hebbian_rua.client.llm.robot_tools import CallWrapper

from rua_eval.agents.cli import ClaudeCodeAgent
from rua_eval.agents.react import FinishingRobotTools, ReactAgent

MAX_RECOVERIES = 3
ENABLE_TIMEOUT_SECONDS = 2.0
RECOVER_DESCRIPTION = (
    "Clear a protective trip that keeps refusing commands (the arm state shows "
    "active_trip). Turns torque off for an instant and back on, holding wherever the "
    "arm settles: it may sag a few millimeters, and the gripper stops squeezing. Then "
    f"move away slowly before retrying. At most {MAX_RECOVERIES} uses per episode; "
    "each use is recorded. Call alone."
)


async def power_cycle(station: StationClient, arm_name: str) -> dict:
    """Torque off, then on again holding where the arm settled; clears any active trip."""
    arm = station.arm(arm_name)
    before = await arm.state()
    trip = getattr(before, "active_trip", None)
    await arm.disable()
    enabled = None
    deadline = asyncio.get_running_loop().time() + ENABLE_TIMEOUT_SECONDS
    while asyncio.get_running_loop().time() < deadline:
        enabled = await arm.enable()
        if enabled.completed:
            break
        await asyncio.sleep(0.05)
    after = await arm.state()
    sag = max(abs(a - b) for a, b in zip(after.measured_joints, before.measured_joints, strict=True))
    recovered = after.mode == ArmMode.holding and getattr(after, "active_trip", None) is None
    return {
        "recovered": recovered,
        "cleared_trip": trip,
        "largest_joint_sag_degrees": round(math.degrees(sag), 1),
        "detail": "Holding where the arm settled." if recovered else f"Still not ready: {enabled}",
    }


class RecoveringRobotTools(FinishingRobotTools):
    """FinishingRobotTools plus `recover`."""

    recoveries: int = 0

    @property
    def tools(self) -> list[RobotToolSpec]:
        recover = RobotToolSpec(
            name="recover",
            description=RECOVER_DESCRIPTION,
            parameters_schema={"type": "object", "properties": {}, "additionalProperties": False},
        )
        return [*super().tools, recover]

    async def execute(
        self,
        calls: Sequence[RobotToolCall],
        wrap: CallWrapper | None = None,
        *,
        expected_revision: int | None = None,
        expected_revisions: Mapping[str, int] | None = None,
    ) -> list[RobotToolResult]:
        if not any(call.name == "recover" for call in calls):
            return await super().execute(
                calls, wrap, expected_revision=expected_revision, expected_revisions=expected_revisions
            )
        if len(calls) != 1:
            text = "Call recover alone; this batch was not executed."
            return [RobotToolResult(c, text, is_error=True, data=text) for c in calls]
        outcome = await self._recover()
        return [RobotToolResult(calls[0], json.dumps(outcome), is_error=not outcome["recovered"], data=outcome)]

    async def _recover(self) -> dict:
        arm = self.station.arm(self.arm)
        before = await arm.state()
        trip = getattr(before, "active_trip", None)
        if before.mode == ArmMode.holding and trip is None:
            return {"recovered": True, "detail": "No active trip; nothing was done.", "uses_left": self._left()}
        if self.recoveries >= MAX_RECOVERIES:
            return {"recovered": False, "detail": f"All {MAX_RECOVERIES} recoveries are used.", "uses_left": 0}
        self.recoveries += 1
        outcome = await power_cycle(self.station, self.arm)
        return {**outcome, "uses_left": self._left()}

    def _left(self) -> int:
        return MAX_RECOVERIES - self.recoveries


class ClaudeCodeRecoverAgent(ClaudeCodeAgent):
    """claude_code with the `recover` tool."""

    name = "claude_code_recover"
    tools_class = RecoveringRobotTools


class ReactRecoverAgent(ReactAgent):
    """react (Gemini) with the `recover` tool."""

    name = "react_recover"
    tools_class = RecoveringRobotTools
