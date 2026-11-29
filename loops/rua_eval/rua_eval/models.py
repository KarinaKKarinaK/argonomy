"""One-shot multimodal model calls for agents that own their loop.

`ask(system, text, images)` sends a system prompt, a user text and labeled JPEGs,
and returns the reply text with token counts. Two backends:

- GeminiModel: the Gemini API (GEMINI_API_KEY), the hackathon's model.
- ClaudeCliModel: `claude -p` with your Claude Code login; no API key, no tools,
  run in an empty directory outside the workspace so no project context leaks in.
"""

import asyncio
import base64
import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ValidationError

from rua_eval.paths import episode_root

# Outside the workspace on purpose: no CLAUDE.md in any parent directory.
CLI_TIMEOUT_SECONDS = 300
LINE_LIMIT = 64 * 1024 * 1024

@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class Model(Protocol):
    name: str

    async def ask(self, system: str, text: str, images: list[tuple[str, bytes]]) -> Reply: ...


class ModelError(RuntimeError):
    pass


def parse_json[Parsed: BaseModel](text: str, schema: type[Parsed]) -> Parsed:
    """The first JSON object in `text` (fenced or bare), validated against `schema`."""
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else text[text.find("{") : text.rfind("}") + 1]
    if not candidate:
        raise ModelError(f"No JSON object in the reply: {text[:300]!r}")
    try:
        return schema.model_validate(json.loads(candidate))
    except (json.JSONDecodeError, ValidationError) as error:
        raise ModelError(f"Reply did not match {schema.__name__}: {error}") from error


class ClaudeCliModel:
    """`claude -p` with stream-json input, so images travel as content blocks."""

    def __init__(self, model: str | None) -> None:
        self.model = model
        self.name = f"claude-cli:{model or 'default'}"

    async def ask(self, system: str, text: str, images: list[tuple[str, bytes]]) -> Reply:
        content: list[dict] = [{"type": "text", "text": text}]
        for label, jpeg in images:
            content.append({"type": "text", "text": f"Image: {label}"})
            content.append(
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}
            )
        message = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
        command = [
            "claude", "-p",
            "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--system-prompt", system,
            "--tools", "",  # a pure model call: no tools
            "--setting-sources", "",
            "--no-session-persistence",
        ]  # fmt: skip
        if self.model:
            command += ["--model", self.model]
        root = episode_root()
        root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="model-", dir=root))
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=directory,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=LINE_LIMIT,
            )
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(message.encode()), CLI_TIMEOUT_SECONDS)
            except TimeoutError as error:
                process.kill()
                await process.wait()
                raise ModelError("claude -p timed out") from error
        finally:
            shutil.rmtree(directory, ignore_errors=True)
        for line in reversed(stdout.decode(errors="replace").splitlines()):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "result":
                if event.get("is_error"):
                    raise ModelError(f"claude -p failed: {event.get('result')}")
                usage = event.get("usage") or {}
                tokens_in = sum(
                    usage.get(key) or 0 for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                )
                return Reply(event.get("result") or "", tokens_in, usage.get("output_tokens") or 0)
        raise ModelError(f"claude -p gave no result (exit {process.returncode}): {stderr.decode(errors='replace')[-500:]}")


class GeminiModel:
    """The Gemini API; needs GEMINI_API_KEY (from ../.env via load_environment)."""

    def __init__(self, model: str | None) -> None:
        if not model:
            raise ValueError("GeminiModel needs a Gemini model ID")
        self.model = model
        self.name = f"gemini:{model}"

    async def ask(self, system: str, text: str, images: list[tuple[str, bytes]]) -> Reply:
        from google import genai
        from google.genai import types

        parts = [types.Part.from_text(text=text)]
        for label, jpeg in images:
            parts.append(types.Part.from_text(text=f"Image: {label}"))
            parts.append(types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"))
        config = types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json")
        async with genai.Client().aio as client:
            response = await client.models.generate_content(
                model=self.model, contents=[types.Content(role="user", parts=parts)], config=config
            )
        usage = response.usage_metadata
        return Reply(
            response.text or "",
            (usage.prompt_token_count or 0) if usage else 0,
            (usage.candidates_token_count or 0) if usage else 0,
        )
