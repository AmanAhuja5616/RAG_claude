"""
Fallback handler tests — Claude → GPT-4o switching under failure conditions.

All Runner.run() calls are mocked so no live API calls are made.

Tests:
  - Primary succeeds → no fallback used
  - Primary hits rate limit → fallback fires → succeeds
  - Primary hits anthropic error → fallback fires → succeeds
  - Both primary and fallback fail → RuntimeError raised
  - Non-retryable error → propagates immediately (no fallback attempt)
  - Context.model_fallback_count incremented on fallback
"""
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch, call

from agents.context import AppContext
from runner.fallback_handler import (
    _is_retryable,
    build_primary_run_config,
    build_fallback_run_config,
    run_with_fallback,
)
from config.settings import settings


def _make_context() -> AppContext:
    return AppContext(user_id="test_user", session_id="user_test_user")


def _make_mock_agent():
    return MagicMock()


def _make_mock_result(answer: str = "Test answer"):
    result = MagicMock()
    result.final_output = answer
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Retryability detection
# ─────────────────────────────────────────────────────────────────────────────

class TestRetryableDetection:

    @pytest.mark.parametrize("message, expected", [
        ("rate limit exceeded", True),
        ("Rate_Limit: 429", True),
        ("429 Too Many Requests", True),
        ("503 Service Unavailable", True),
        ("anthropic overloaded", True),
        ("litellm provider not found", True),
        ("context_length_exceeded", True),
        ("max_tokens reached", True),
        ("InputGuardrailTripwireTriggered", False),
        ("ValueError: invalid SQL", False),
        ("pydantic validation error", False),
        ("RuntimeError: bad config", False),
    ])
    def test_retryable_classification(self, message: str, expected: bool):
        exc = Exception(message)
        assert _is_retryable(exc) is expected


# ─────────────────────────────────────────────────────────────────────────────
# run_with_fallback
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_primary_success_no_fallback():
    """When primary succeeds, no fallback is used and count stays 0."""
    agent = _make_mock_agent()
    context = _make_context()
    primary_config = build_primary_run_config()
    fallback_config = build_fallback_run_config()
    mock_result = _make_mock_result("Primary answer")

    with patch("runner.fallback_handler.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.return_value = mock_result
        result = await run_with_fallback(
            agent, "test query", context,
            primary_config, fallback_config
        )

    assert result is mock_result
    assert context.model_fallback_count == 0
    mock_run.assert_called_once()


@pytest.mark.asyncio
async def test_rate_limit_triggers_fallback():
    """Rate-limit error on primary should trigger fallback and succeed."""
    agent = _make_mock_agent()
    context = _make_context()
    primary_config = build_primary_run_config()
    fallback_config = build_fallback_run_config()
    mock_fallback_result = _make_mock_result("Fallback answer")

    call_count = 0

    async def side_effect(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise Exception("rate limit exceeded: 429")
        return mock_fallback_result

    with patch("runner.fallback_handler.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.side_effect = side_effect
        result = await run_with_fallback(
            agent, "test query", context,
            primary_config, fallback_config
        )

    assert result is mock_fallback_result
    assert context.model_fallback_count == 1
    assert mock_run.call_count == 2


@pytest.mark.asyncio
async def test_fallback_uses_gpt4o_config():
    """On fallback, the second Runner.run() call must use the fallback RunConfig."""
    agent = _make_mock_agent()
    context = _make_context()
    primary_config = build_primary_run_config()
    fallback_config = build_fallback_run_config()

    received_configs = []

    async def side_effect(*args, **kwargs):
        cfg = kwargs.get("run_config")
        received_configs.append(cfg)
        if len(received_configs) == 1:
            raise Exception("rate limit exceeded")
        return _make_mock_result()

    with patch("runner.fallback_handler.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.side_effect = side_effect
        await run_with_fallback(
            agent, "test query", context,
            primary_config, fallback_config
        )

    assert len(received_configs) == 2
    assert received_configs[0].model == settings.primary_model
    assert received_configs[1].model == settings.fallback_model


@pytest.mark.asyncio
async def test_both_models_fail_raises_runtime_error():
    """If both primary and fallback fail, RuntimeError should be raised."""
    agent = _make_mock_agent()
    context = _make_context()
    primary_config = build_primary_run_config()
    fallback_config = build_fallback_run_config()

    async def always_fail(*args, **kwargs):
        raise Exception("rate limit exceeded on both models")

    with patch("runner.fallback_handler.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.side_effect = always_fail
        with pytest.raises(RuntimeError, match="Both primary"):
            await run_with_fallback(
                agent, "test query", context,
                primary_config, fallback_config
            )


@pytest.mark.asyncio
async def test_non_retryable_error_propagates_immediately():
    """A non-retryable error should propagate without triggering fallback."""
    agent = _make_mock_agent()
    context = _make_context()
    primary_config = build_primary_run_config()
    fallback_config = build_fallback_run_config()

    async def raise_non_retryable(*args, **kwargs):
        raise ValueError("invalid input — not retryable")

    with patch("runner.fallback_handler.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.side_effect = raise_non_retryable
        with pytest.raises(ValueError, match="invalid input"):
            await run_with_fallback(
                agent, "test query", context,
                primary_config, fallback_config
            )

    # Fallback must NOT have been attempted
    assert mock_run.call_count == 1
    assert context.model_fallback_count == 0


@pytest.mark.asyncio
async def test_fallback_count_not_incremented_on_success():
    """model_fallback_count must stay 0 when primary succeeds."""
    agent = _make_mock_agent()
    context = _make_context()
    primary_config = build_primary_run_config()
    fallback_config = build_fallback_run_config()

    with patch("runner.fallback_handler.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.return_value = _make_mock_result()
        await run_with_fallback(agent, "q", context, primary_config, fallback_config)

    assert context.model_fallback_count == 0
