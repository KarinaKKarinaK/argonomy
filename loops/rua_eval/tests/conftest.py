"""Let tests build RUA robot tools without a station.

hebbian-rua 0.1.11's RobotTools hands `lease._guard` to its native layer in the
constructor; 0.1.2 did not. The tests build tools with `None` for the station and
lease and replace whatever they call, so give those a native stand-in that answers
`context()` and refuses to reach a station. Tools built with a real lease are untouched.
"""

from types import SimpleNamespace

import pytest
from hebbian_rua.client.llm import robot_tools


class OfflineNative:
    def configured(self, configuration: object) -> "OfflineNative":
        del configuration
        return self

    async def context(self) -> dict:
        return {"profile": "fake-so101"}

    def history(self) -> None:
        return None

    async def execute(self, *arguments: object, **options: object) -> None:
        raise AssertionError("a test reached the station through offline robot tools")


@pytest.fixture(autouse=True)
def offline_robot_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    real_native = robot_tools._native
    real_init = robot_tools.RobotTools.__init__

    def native_tools(guard: object, *arguments: object) -> object:
        if guard is None:
            return OfflineNative()
        return real_native.NativeTools(guard, *arguments)

    def init(self, station, lease, arm, cameras=(), **options):  # noqa: ANN001, ANN202
        if lease is None:
            lease = SimpleNamespace(_guard=None)
        real_init(self, station, lease, arm, cameras, **options)

    monkeypatch.setattr(robot_tools, "_native", SimpleNamespace(NativeTools=native_tools))
    monkeypatch.setattr(robot_tools.RobotTools, "__init__", init)
