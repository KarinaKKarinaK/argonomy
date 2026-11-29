"""A scripted stand-in for the Gemini client, shared by the loop tests."""

from typing import Self

from google.genai import types


def _response(part: types.Part) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(role="model", parts=[part]),
                finish_reason=types.FinishReason.STOP,
            )
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=100, candidates_token_count=10
        ),
    )


def model_turn(name: str, arguments: dict) -> types.GenerateContentResponse:
    """A response that calls one tool."""
    return _response(
        types.Part(function_call=types.FunctionCall(name=name, args=arguments))
    )


def model_text(text: str) -> types.GenerateContentResponse:
    """A response with text only."""
    return _response(types.Part.from_text(text=text))


class FakeGemini:
    """Stands in for genai.Client().aio: returns queued responses, records requests."""

    def __init__(self, responses: list[types.GenerateContentResponse]) -> None:
        self.responses = responses
        self.requests: list[list[types.Content]] = []
        self.configs: list[types.GenerateContentConfig] = []
        self.models = self

    async def generate_content(
        self, *, model: str, config: types.GenerateContentConfig, contents: list
    ) -> types.GenerateContentResponse:
        del model
        self.requests.append(list(contents))
        self.configs.append(config)
        return self.responses.pop(0)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        pass


def images_in(contents: list[types.Content]) -> int:
    return sum(1 for c in contents for p in c.parts or [] if p.inline_data is not None)
