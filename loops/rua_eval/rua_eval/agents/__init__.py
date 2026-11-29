"""Agent registry. Add a new architecture here to make it runnable by name."""

from collections.abc import Callable

from rua_eval.agents.base import Agent
from rua_eval.agents.cli import ClaudeCodeAgent, CodexAgent
from rua_eval.agents.code import (
    ClaudeCodeAmpAgent,
    ClaudeCodeAmpPracticeAgent,
    CodexAmpAgent,
    CodexAmpPracticeAgent,
)
from rua_eval.agents.embo import EmboAgent, EmboNotesAgent, EmboPlanAgent
from rua_eval.agents.gemini_amp import GeminiAmpAgent
from rua_eval.agents.gemini_harness import GeminiHarnessAgent
from rua_eval.agents.harness import (
    ClaudeCodeHarnessAgent,
    CodexHarnessAgent,
    CodexHarnessJointsAgent,
)
from rua_eval.agents.noop import NoopAgent
from rua_eval.agents.react import ReactAgent
from rua_eval.agents.recovery import ClaudeCodeRecoverAgent, ReactRecoverAgent
from rua_eval.agents.scripted import ScriptedAgent
from rua_eval.agents.search import SearchAgent, SearchClaudeAgent

AGENTS: dict[str, Callable[[str | None], Agent]] = {
    "noop": NoopAgent,  # plumbing check: finishes at once
    "scripted": ScriptedAgent,
    "react": ReactAgent,  # Gemini API
    "claude_code": ClaudeCodeAgent,  # Claude Code login, no API key
    "codex": CodexAgent,  # ChatGPT login via Codex, no API key
    "claude_code_harness": ClaudeCodeHarnessAgent,  # claude_code with effort, nudges, no early give-up
    "codex_harness": CodexHarnessAgent,  # codex with effort, nudges, no early give-up
    "codex_harness_joints": CodexHarnessJointsAgent,  # codex_harness plus joint-target steps
    "gemini_harness": GeminiHarnessAgent,  # the harness rules on the Gemini API (agents/gemini_harness.py)
    # Code as policy after Apple's AMP1 (agents/code.py): python kernel + finish
    "claude_code_amp": ClaudeCodeAmpAgent,
    "codex_amp": CodexAmpAgent,
    "gemini_amp": GeminiAmpAgent,  # the same code-as-policy agent on the Gemini API (agents/gemini_amp.py)
    # ... plus AMP1+'s workspace and a debrief after each episode
    "claude_code_amp_practice": ClaudeCodeAmpPracticeAgent,
    "codex_amp_practice": CodexAmpPracticeAgent,
    "claude_code_recover": ClaudeCodeRecoverAgent,  # claude_code plus the recover tool
    "react_recover": ReactRecoverAgent,  # react plus the recover tool
    # Test-time search + memory + verification, oracle object poses (agents/search.py)
    "search_oracle": SearchAgent,  # Gemini API
    "search_oracle_claude": SearchClaudeAgent,  # Claude Code login, no API key
    # react plus Embo-Harness's planning and notes (agents/embo.py), Gemini API
    "embo": EmboAgent,  # plan + notes
    "embo_plan": EmboPlanAgent,
    "embo_notes": EmboNotesAgent,
}
