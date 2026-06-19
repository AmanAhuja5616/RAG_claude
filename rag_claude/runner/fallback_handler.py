"""
Claude → GPT-4o fallback handler.

When the primary model (Claude via LiteLLM) fails — due to rate limits,
API errors, or context length exceeded — this module catches the exception,
swaps the RunConfig model to GPT-4o, increments the fallback counter in
AppContext, and retries the Runner.run() call once.

SDK primitives used:
    RunConfig(model=...)  — per-run model override
    RunContextWrapper[AppContext]  — to mark fallback in context

Design decision: ONE retry with the fallback model.
If the fallback also fails, the exception propagates to app_runner.py
which returns a safe error message to the user.

Error types caught:
    openai.APIStatusError        — 429 rate limit, 500 server error
    openai.APIConnectionError    — network failure
    anthropic.APIStatusError     — Claude-specific errors via LiteLLM
    Exception with "litellm"     — LiteLLM routing failures
"""
from __future__ import annotations

import structlog
from agents import Agent, Runner, RunConfig
from agents.models.multi_provider import MultiProvider

from agents.context import AppContext
from config.settings import settings

logger = structlog.get_logger(__name__)

# Errors that indicate the primary model is unavailable
_RETRYABLE_MESSAGES = (
    "rate limit",
    "rate_limit",
    "429",
    "503",
    "overloaded",
    "litellm",
    "anthropic",
    "context_length_exceeded",
    "max_tokens",
)


def _is_retryable(exc: Exception) -> bool:
    """Return True if the exception is a primary-model failure worth retrying."""
    msg = str(exc).lower()
    return any(kw in msg for kw in _RETRYABLE_MESSAGES)


def build_primary_run_config(
    call_model_input_filter=None,
    handoff_input_filter=None,
) -> RunConfig:
    """
    Build RunConfig for the primary Claude model.

    Uses MultiProvider() which auto-routes:
    - "litellm/anthropic/claude-*"  → LiteLLMProvider → Anthropic
    - "gpt-4o", "gpt-4o-mini"       → OpenAIProvider

    Args:
        call_model_input_filter: Callable to trim context before each model call.
        handoff_input_filter:    Callable to clean context on handoff.

    Returns:
        RunConfig ready to pass to Runner.run().
    """
    return RunConfig(
        model=settings.primary_model,
        model_provider=MultiProvider(),
        call_model_input_filter=call_model_input_filter,
        handoff_input_filter=handoff_input_filter,
    )


def build_fallback_run_config(
    call_model_input_filter=None,
    handoff_input_filter=None,
) -> RunConfig:
    """
    Build RunConfig for the OpenAI GPT-4o fallback model.

    Returns:
        RunConfig with model overridden to settings.fallback_model.
    """
    return RunConfig(
        model=settings.fallback_model,
        model_provider=MultiProvider(),
        call_model_input_filter=call_model_input_filter,
        handoff_input_filter=handoff_input_filter,
    )


async def run_with_fallback(
    agent: Agent[AppContext],
    user_input: str,
    context: AppContext,
    run_config_primary: RunConfig,
    run_config_fallback: RunConfig,
    **runner_kwargs,
):
    """
    Run an agent with automatic Claude → GPT-4o fallback.

    Tries the primary RunConfig first. If a retryable model error occurs,
    marks the fallback in context, logs a warning, and retries with GPT-4o.

    Args:
        agent:                The agent to run (typically NEXUS).
        user_input:           The user's message for this turn.
        context:              AppContext for this run.
        run_config_primary:   RunConfig using Claude.
        run_config_fallback:  RunConfig using GPT-4o.
        **runner_kwargs:      Additional kwargs forwarded to Runner.run()
                              (e.g. hooks=, session=, max_turns=).

    Returns:
        RunResult from Runner.run().

    Raises:
        Exception: if BOTH primary and fallback fail.
    """
    # ── Primary attempt (Claude) ───────────────────────────────────────────────
    try:
        result = await Runner.run(
            agent,
            user_input,
            context=context,
            run_config=run_config_primary,
            **runner_kwargs,
        )
        logger.info(
            "run_primary_success",
            user_id=context.user_id,
            model=settings.primary_model,
        )
        return result

    except Exception as primary_exc:
        if not _is_retryable(primary_exc):
            # Non-retryable error (e.g. bad input, guardrail tripwire) — re-raise
            logger.error(
                "run_primary_non_retryable_error",
                user_id=context.user_id,
                error=str(primary_exc),
            )
            raise

        logger.warning(
            "run_primary_fallback_triggered",
            user_id=context.user_id,
            primary_model=settings.primary_model,
            fallback_model=settings.fallback_model,
            error=str(primary_exc)[:200],
        )
        context.mark_fallback()

    # ── Fallback attempt (GPT-4o) ──────────────────────────────────────────────
    try:
        result = await Runner.run(
            agent,
            user_input,
            context=context,
            run_config=run_config_fallback,
            **runner_kwargs,
        )
        logger.info(
            "run_fallback_success",
            user_id=context.user_id,
            fallback_model=settings.fallback_model,
            fallback_count=context.model_fallback_count,
        )
        return result

    except Exception as fallback_exc:
        logger.error(
            "run_fallback_also_failed",
            user_id=context.user_id,
            error=str(fallback_exc),
        )
        raise RuntimeError(
            f"Both primary ({settings.primary_model}) and fallback "
            f"({settings.fallback_model}) models failed. "
            f"Primary error: {primary_exc}. "
            f"Fallback error: {fallback_exc}"
        ) from fallback_exc
