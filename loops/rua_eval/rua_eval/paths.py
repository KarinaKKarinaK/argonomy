"""Where agent CLIs get their empty per-episode directories."""

import os
import tempfile
from pathlib import Path


def episode_root() -> Path:
    """RUA_EVAL_AGENT_DIR, else the system temp directory. Keep it short (a Unix socket
    path must fit 104 bytes on macOS) and outside any project, so no CLAUDE.md is
    found above it."""
    return Path(os.environ.get("RUA_EVAL_AGENT_DIR") or Path(tempfile.gettempdir()) / "rua_eval_agents")
