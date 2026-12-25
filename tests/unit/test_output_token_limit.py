"""Output-token limits are sent to hosted providers, and cut-off answers fail cleanly.

Every request goes to an httpx.MockTransport: no network, no API key is real.
"""

import json
from collections.abc import Callable

import httpx
import pytest

from backend.app.core.config import Settings
from backend.app.models.domain import DocumentChunk, RetrievedChunk
from backend.app.services.answer_provider import (
    ProviderError,
    ProviderOutputTruncatedError,
    RoutedAnswerProvider,
)

LIMIT = 300
ANSWER = {"answer": "Grounded answer.", "source_chunk_ids": ["chunk-1"], "confidence": 0.9}
CHUNK = RetrievedChunk(
    DocumentChunk("doc", "chunk-1", "safe.txt", "version", "Relevant evidence.", 2), 0.9
)


def _provider(
    name: str, respond: Callable[[httpx.Request], httpx.Response], **settings: object
) -> tuple[RoutedAnswerProvider, list[httpx.Request]]:
    values: dict[str, object] = {
        "LLM_PROVIDER": name,
        "PROVIDER_RETRY_COUNT": 2,
        "PROVIDER_MAX_OUTPUT_TOKENS": LIMIT,
    }
    if name != "ollama":
        values[f"{name.upper()}_API_KEY"] = "mock-transport-key"
    values.update(settings)
    provider = RoutedAnswerProvider(Settings(_env_file=None, **values))
    provider._client.close()
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return respond(request)

    provider._client = httpx.Client(transport=httpx.MockTransport(record))
    return provider, requests


def _chat(content: str, finish_reason: str | None, completion_tokens: int = 20) -> httpx.Response:
    choice: dict[str, object] = {"message": {"content": content}}
    if finish_reason is not None:
        choice["finish_reason"] = finish_reason
    return httpx.Response(
        200,
        json={
            "choices": [choice],
            "usage": {"prompt_tokens": 50, "completion_tokens": completion_tokens},
        },
    )


def _gemini(content: str, finish_reason: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {"content": {"parts": [{"text": content}]}, "finishReason": finish_reason}
            ],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": LIMIT},
        },
    )


def _request(provider: RoutedAnswerProvider):
    try:
        return provider._request("Private test question?", [CHUNK], "model-x")
    finally:
        provider.close()


@pytest.mark.parametrize("name, host", [("openai", "api.openai.com"), ("groq", "api.groq.com")])
def test_chat_providers_send_the_configured_limit(name: str, host: str) -> None:
    provider, requests = _provider(name, lambda _request: _chat(json.dumps(ANSWER), "stop"))

    result = _request(provider)

    payload = json.loads(requests[0].content)
    assert requests[0].url.host == host
    assert payload["max_completion_tokens"] == LIMIT
    assert "max_tokens" not in payload
    assert result.answer == "Grounded answer."


def test_gemini_sends_the_configured_limit() -> None:
    provider, requests = _provider("gemini", lambda _request: _gemini(json.dumps(ANSWER), "STOP"))

    result = _request(provider)

    payload = json.loads(requests[0].content)
    assert payload["generationConfig"]["maxOutputTokens"] == LIMIT
    assert result.answer == "Grounded answer."


@pytest.mark.parametrize("name", ["openai", "groq"])
def test_chat_output_cut_at_the_limit_is_reported_and_not_retried(name: str) -> None:
    provider, requests = _provider(
        name, lambda _request: _chat('{"answer": "The budget is 55 thou', "length", LIMIT)
    )

    with pytest.raises(ProviderOutputTruncatedError) as raised:
        _request(provider)

    assert raised.value.error_code == "output_truncated"
    assert len(requests) == 1  # the same request would hit the same limit again


def test_truncation_wins_even_when_the_cut_leaves_valid_json() -> None:
    provider, _requests = _provider(
        "openai", lambda _request: _chat(json.dumps(ANSWER), "length", LIMIT)
    )

    with pytest.raises(ProviderOutputTruncatedError):
        _request(provider)


def test_gemini_max_tokens_finish_reason_is_reported() -> None:
    provider, requests = _provider(
        "gemini", lambda _request: _gemini('{"answer": "The budget', "MAX_TOKENS")
    )

    with pytest.raises(ProviderOutputTruncatedError):
        _request(provider)
    assert len(requests) == 1


def test_gemini_cut_off_with_no_text_is_reported_as_truncated() -> None:
    def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]},
        )

    provider, _requests = _provider("gemini", respond)

    with pytest.raises(ProviderOutputTruncatedError):
        _request(provider)


def test_unparseable_json_at_the_limit_without_a_stop_reason_is_truncation() -> None:
    provider, _requests = _provider(
        "groq", lambda _request: _chat('{"answer": "The budget is', None, LIMIT)
    )

    with pytest.raises(ProviderOutputTruncatedError):
        _request(provider)


def test_unparseable_json_below_the_limit_stays_an_invalid_response() -> None:
    provider, _requests = _provider("openai", lambda _request: _chat("not json", "stop", 5))

    with pytest.raises(ProviderError) as raised:
        _request(provider)

    assert not isinstance(raised.value, ProviderOutputTruncatedError)
    assert "invalid response" in str(raised.value)


def test_ollama_length_stop_is_reported_as_truncated() -> None:
    def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"answer": "The budget'},
                "done_reason": "length",
                "prompt_eval_count": 50,
                "eval_count": 2048,
            },
        )

    provider, _requests = _provider("ollama", respond)

    with pytest.raises(ProviderOutputTruncatedError):
        _request(provider)


def test_limit_setting_is_validated() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, PROVIDER_MAX_OUTPUT_TOKENS=0)
    assert Settings(_env_file=None).PROVIDER_MAX_OUTPUT_TOKENS == 2048
