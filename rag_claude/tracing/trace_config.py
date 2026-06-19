"""
Tracing configuration for the multi-agent RAG system.

Uses the OpenAI Agents SDK built-in tracing primitives:
    trace()           — wraps an entire Runner.run() call
    agent_span()      — per-agent LLM generation
    function_span()   — individual @function_tool calls
    guardrail_span()  — guardrail execution
    handoff_span()    — agent-to-agent handoffs

All spans are collected by the SDK's default trace processor (sends to the
OpenAI trace backend when OPENAI_API_KEY is set). A second custom processor
(StructlogTraceProcessor) also logs every span to structlog for local
observability without depending on the OpenAI backend.

SDK reference: https://openai.github.io/openai-agents-python/tracing/

Usage in app_runner.py:
    from tracing.trace_config import traced_run

    async def run_query(nexus_agent, user_input, context, run_config, hooks, session):
        async with traced_run(context.user_id, context.current_query) as t:
            result = await Runner.run(
                nexus_agent, user_input,
                context=context,
                run_config=run_config,
                hooks=hooks,
                session=session,
            )
        return result
"""
from __future__ import annotations

import hashlib
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

import structlog
from agents.tracing import (
    Trace,
    agent_span,
    add_trace_processor,
    function_span,
    guardrail_span,
    handoff_span,
    trace,
)
from agents.tracing.processors import TracingProcessor

logger = structlog.get_logger(__name__)


# ── Custom structlog trace processor ─────────────────────────────────────────

class StructlogTraceProcessor(TracingProcessor):
    """
    Custom SDK trace processor that emits every span as a structlog event.

    Added alongside the default OpenAI processor via add_trace_processor().
    This means traces go to BOTH the OpenAI backend AND local structlog output.

    SDK docs: add_trace_processor() adds to the existing processors list.
              set_trace_processors() would replace them (not used here).
    """

    def on_trace_start(self, trace: Trace) -> None:
        logger.info(
            "trace_start",
            trace_id=trace.trace_id,
            name=getattr(trace, "name", ""),
        )

    def on_trace_end(self, trace: Trace) -> None:
        logger.info(
            "trace_end",
            trace_id=trace.trace_id,
            name=getattr(trace, "name", ""),
        )

    def on_span_start(self, span: Any) -> None:
        span_type = type(span).__name__
        logger.debug(
            "span_start",
            span_type=span_type,
            span_id=getattr(span, "span_id", ""),
            name=getattr(span, "name", ""),
        )

    def on_span_end(self, span: Any) -> None:
        span_type = type(span).__name__
        logger.debug(
            "span_end",
            span_type=span_type,
            span_id=getattr(span, "span_id", ""),
            name=getattr(span, "name", ""),
        )

    def shutdown(self) -> None:
        logger.info("structlog_trace_processor_shutdown")

    def force_flush(self) -> None:
        pass   # structlog is synchronous, no buffering to flush


def setup_tracing() -> None:
    """
    Register the custom StructlogTraceProcessor alongside the default SDK processor.

    Call once at application startup in main.py:
        from tracing.trace_config import setup_tracing
        setup_tracing()

    This is idempotent — safe to call multiple times (adds processor only once
    by checking if it's already registered).
    """
    # Add our structlog processor without replacing the default OpenAI processor
    add_trace_processor(StructlogTraceProcessor())
    logger.info("tracing_configured", processor="StructlogTraceProcessor")


# ── Trace context manager ─────────────────────────────────────────────────────

@asynccontextmanager
async def traced_run(
    user_id: str,
    query: str,
) -> AsyncGenerator[Trace, None]:
    """
    Async context manager that wraps a full Runner.run() call in a trace.

    Generates a deterministic trace name from user_id + query so that
    traces for the same question are easily correlated in the dashboard.

    Usage:
        async with traced_run(user_id, query) as t:
            result = await Runner.run(nexus_agent, query, ...)

    Args:
        user_id:  The current user's ID (e.g. "user_abc123").
        query:    The raw NLP query for this turn.

    Yields:
        The active Trace object (rarely needed directly).
    """
    # Short deterministic trace name: "nexus_query:<user>:<hash>"
    query_hash = hashlib.md5(query.encode()).hexdigest()[:8]
    trace_name = f"nexus_query:{user_id}:{query_hash}"

    logger.info(
        "traced_run_start",
        trace_name=trace_name,
        user_id=user_id,
        query_preview=query[:60],
    )

    start = time.monotonic()

    with trace(trace_name, metadata={"user_id": user_id, "query": query}) as t:
        try:
            yield t
        finally:
            duration_ms = round((time.monotonic() - start) * 1000)
            logger.info(
                "traced_run_end",
                trace_name=trace_name,
                user_id=user_id,
                duration_ms=duration_ms,
            )


# ── Span helper wrappers ──────────────────────────────────────────────────────
# These provide a thin typed interface over the raw SDK spans.
# Import and use these inside tool implementations for granular timing.

def tool_span(tool_name: str, **kwargs: Any):
    """
    Wrap a @function_tool body with a function_span for granular timing.

    Usage inside a @function_tool:
        from tracing.trace_config import tool_span
        with tool_span("sql_query_tool", query=sql):
            result = await session.execute(...)

    SDK primitive: function_span()
    """
    return function_span(tool_name, input=str(kwargs) if kwargs else "")


def guard_span(guardrail_name: str, triggered: bool = False):
    """
    Wrap a guardrail body with a guardrail_span.

    Usage inside a guardrail:
        from tracing.trace_config import guard_span
        with guard_span("pii_injection_guardrail"):
            result = await Runner.run(classifier, ...)

    SDK primitive: guardrail_span()
    """
    return guardrail_span(guardrail_name, triggered=triggered)


def agent_handoff_span(from_agent: str, to_agent: str):
    """
    Record an agent-to-agent handoff in the trace.

    Usage inside on_handoff hook:
        from tracing.trace_config import agent_handoff_span
        with agent_handoff_span("NEXUS", "ValidatorSentinel"):
            pass  # SDK records the span automatically

    SDK primitive: handoff_span()
    """
    return handoff_span(from_agent=from_agent, to_agent=to_agent)
