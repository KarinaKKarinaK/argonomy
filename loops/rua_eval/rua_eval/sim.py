"""Client for the simulator's privileged scene control (so101_sim/world.py).

Only the evaluator and baselines use this. Agents under test see the robot only
through RUA, as they would on hardware.
"""

import asyncio
import json
import urllib.error
import urllib.request

DEFAULT_SIM_CONTROL = "http://127.0.0.1:8782"


class SimControl:
    timeout = 10  # seconds per request

    def __init__(self, url: str = DEFAULT_SIM_CONTROL) -> None:
        self.url = url.rstrip("/")

    async def arrange(self, scene: dict) -> dict:
        """Place objects and sheets, set the marker and clear the ink."""
        return await asyncio.to_thread(self._request, "POST", "/scene", scene)

    async def state(self) -> dict:
        """True object poses, tool point, zone, paper and ink."""
        return await asyncio.to_thread(self._request, "GET", "/state", None)

    def _request(self, method: str, path: str, body: dict | None) -> dict:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.url + path, data=data, method=method, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Sim control {path}: {error.read().decode()}") from error
