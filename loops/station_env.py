"""Launch the RUA station with LiveKit settings from Loops Studio's private .env."""

import os
import sys
from pathlib import Path

LIVEKIT_KEYS = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "HEBBIAN_PHONE_PAGE_URL")
ENV_FILE = Path(__file__).with_name(".env")


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: station_env.py COMMAND [ARG ...]")
    environment = os.environ.copy()
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text().splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                name, value = line.split("=", 1)
                if name.strip() in LIVEKIT_KEYS and not environment.get(name.strip()):
                    environment[name.strip()] = value.strip().strip('"').strip("'")
    os.execvpe(sys.argv[1], sys.argv[1:], environment)


if __name__ == "__main__":
    main()
