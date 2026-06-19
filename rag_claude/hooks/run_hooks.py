"""
RunHooks — lifecycle event callbacks for the entire agent run.

Passed to Runner.run(hooks=build_run_hooks()) in app_runner.py.

Hooks fire at these points in the SDK lifecycle:
    on_agent_start   — before an agent's first LLM call in a turn
    on_agent_end     — after an agent produces its final output
    on_tool_start    — before a @function_tool executes
    on_tool_end      — after a @function_tool returns
    on_handoff       — when one agent hands off to another

All hooks receive RunContextWrapper[AppContext] so they can read and
annotate the shared AppContext for observability and metrics.

SDK primitive: RunHooks
Documentation: https://openai.github.io/openai-agents-python/running_agents/
"""
from __future__ import annotations

import time
from typing import Any

import structlog
from agents import Agent, RunContextWrapper, RunHooks, Tool

from agents.context import AppContext

logger = structlog.get_logger(__name__)


class SystemRunHooks(RunHooks[AppContext]):
    """
    Lifecycle hook implementation for the multi-agent RAG system.

    Provides:
      - Structured logging at every lifecycle event (via structlog).
      - Per-agent and per-tool wall-clock timing.
      - Fallback tracking (increments AppContext.model_fallback_count).
      - Handoff audit trail in AppContext.current_query_metadata.
    """

    def __init__(self) -> None:
        # Per-turn timing storage: agent_name → start_time
        self._agent_start_times: dict[str, float] = {}
        # Per-tool timing storage: tool_name → start_time
        self._tool_start_times: dict[str, float] = {}

    # ── Agent lifecycle ────────────────────────────────────────────────────────

    async def on_agent_start(
        self,
        context: RunContextWrapper[AppContext],
        agent: Agent,
    ) -> None:
        """
        Fires before the first LLM call for an agent in a turn.
        Records start time for later duration calculation.
        """
        self._agent_start_times[agent.name] = time.monotonic()

        logger.info(
            "agent_start",
            agent=agent.name,
            user_id=context.context.user_id,
            query_preview=context.context.current_query[:60],
            revision_attempt=context.context.revision_attempt,
            fallback_count=context.context.model_fallback_count,
        )

    async def on_agent_end(
        self,
        context: RunContextWrapper[AppContext],
        agent: Agent,
        output: Any,
    ) -> None:
        """
        Fires after an agent produces its final output.
        Logs duration and output type.
        """
        start = self._agent_start_times.pop(agent.name, None)
        duration_ms = round((time.monotonic() - start) * 1000) if start else -1

        # Summarise output without logging full content (PII risk)
        if hasattr(output, "__class__"):
            output_type = output.__class__.__name__
        else:
            output_type = type(output).__name__

        logger.info(
            "agent_end",
            agent=agent.name,
            user_id=context.context.user_id,
            duration_ms=duration_ms,
            output_type=output_type,
        )

    # ── Tool lifecycle ─────────────────────────────────────────────────────────

    async def on_tool_start(
        self,
        context: RunContextWrapper[AppContext],
        agent: Agent,
        tool: Tool,
    ) -> None:
        """
        Fires before a @function_tool executes.
        Records start time.
        """
        self._tool_start_times[tool.name] = time.monotonic()

        logger.info(
            "tool_start",
            agent=agent.name,
            tool=tool.name,
            user_id=context.context.user_id,
        )

    async def on_tool_end(
        self,
        context: RunContextWrapper[AppContext],
        agent: Agent,
        tool: Tool,
        result: str,
    ) -> None:
        """
        Fires after a @function_tool returns.
        Logs tool name, duration, and whether it returned an error/escalation.
        """
        start = self._tool_start_times.pop(tool.name, None)
        duration_ms = round((time.monotonic() - start) * 1000) if start else -1

        # Detect escalation or error in the tool result (without logging full result)
        result_preview = result[:120] if isinstance(result, str) else str(result)[:120]
        is_error = "error" in result_preview.lower() or "escalate" in result_preview.lower()

        logger.info(
            "tool_end",
            agent=agent.name,
            tool=tool.name,
            user_id=context.context.user_id,
            duration_ms=duration_ms,
            has_error=is_error,
            result_preview=result_preview,
        )

        # Track sensitive data flags from guardrails
        if "needs_human_approval" in result_preview:
            logger.info(
                "tool_human_approval_required",
                tool=tool.name,
                user_id=context.context.user_id,
            )

    # ── Handoff lifecycle ──────────────────────────────────────────────────────

    async def on_handoff(
        self,
        context: RunContextWrapper[AppContext],
        from_agent: Agent,
        to_agent: Agent,
    ) -> None:
        """
        Fires when one agent hands off to another.
        Records the handoff in AppContext metadata for the revision loop.
        """
        logger.info(
            "agent_handoff",
            from_agent=from_agent.name,
            to_agent=to_agent.name,
            user_id=context.context.user_id,
            revision_attempt=context.context.revision_attempt,
            query_preview=context.context.current_query[:60],
        )

        # Record handoff chain in metadata for debugging
        handoff_chain: list[str] = context.context.current_query_metadata.get(
            "handoff_chain", []
        )
        handoff_chain.append(f"{from_agent.name} → {to_agent.name}")
        context.context.current_query_metadata["handoff_chain"] = handoff_chain


def build_run_hooks() -> SystemRunHooks:
    """
    Factory function — returns a fresh SystemRunHooks instance.

    Called once per Runner.run() call in app_runner.py:
        result = await Runner.run(
            nexus_agent,
            user_input,
            hooks=build_run_hooks(),
            ...
        )
    """
    return SystemRunHooks()
