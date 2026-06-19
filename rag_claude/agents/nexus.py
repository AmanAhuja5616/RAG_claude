"""
NEXUS — Central Orchestrator Agent.

The top-level agent that:
  1. Receives all user NLP queries.
  2. Coordinates DataPilot, WebSentinel, and MemoryLedger as tools.
  3. Synthesises a cited draft answer.
  4. Hands off to ValidatorSentinel for grounding verification.

Model: Claude-3.5-Sonnet (primary) via LiteLLM.
       GPT-4o (fallback) when Claude errors or rate-limits.

SDK primitives used:
    Agent(tools=[...as_tool(...)], handoffs=[handoff(...)])
    RunConfig(model_provider=MultiProvider(), call_model_input_filter=...)
    RunHooks (on_agent_start, on_handoff, on_tool_end)
    @input_guardrail (pii_and_injection_guardrail) — added in Batch 4
    @output_guardrail (data_leakage_guardrail)     — added in Batch 4
    SQLiteSession                                   — added in Batch 6
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import structlog
from agents import Agent, ModelSettings, RunContextWrapper, handoff
from agents.extensions.models.litellm_model import LitellmModel

from agents.context import AppContext
from agents.validator_sentinel import build_validator_sentinel
from config.settings import settings
from guardrails.input_guardrails import (
    pii_and_injection_guardrail,
    sensitive_query_guardrail,
)
from guardrails.output_guardrails import (
    data_leakage_guardrail,
    hallucination_safety_guardrail,
)

logger = structlog.get_logger(__name__)

_PROMPT_PATH = Path(__file__).parent / "prompts" / "nexus_system.txt"
_SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")


# ── Handoff callback ───────────────────────────────────────────────────────────

async def _on_handoff_to_validator(ctx: RunContextWrapper[AppContext]) -> None:
    """
    Runs immediately when NEXUS triggers a handoff to ValidatorSentinel.

    Logs the event and increments the relevant context metric for tracing.
    The handoff_span() tracing wrapper is added in Batch 4 (tracing/trace_config.py).
    """
    logger.info(
        "nexus_handoff_to_validator",
        user_id=ctx.context.user_id,
        query=ctx.context.current_query,
        revision_attempt=ctx.context.revision_attempt,
    )


# ── Input context trimmer (token management) ──────────────────────────────────

def trim_context_filter(
    ctx: RunContextWrapper[AppContext],
    model_input: list[Any],
) -> list[Any]:
    """
    RunConfig.call_model_input_filter — trims the conversation history
    before each model call to prevent context window overflow.

    Strategy:
      - Always keep the system prompt (index 0) and the last user message.
      - If the total number of messages exceeds 20, drop the oldest
        non-system messages first, keeping the most recent 15.

    This is a simple length-based trimmer. In production, replace with
    a token-counting trimmer using tiktoken.
    """
    MAX_MESSAGES = 20
    KEEP_RECENT = 15

    if len(model_input) <= MAX_MESSAGES:
        return model_input

    # Always keep system prompt (first message) and trim from the middle
    system_messages = [m for m in model_input if getattr(m, "role", None) == "system"]
    non_system = [m for m in model_input if getattr(m, "role", None) != "system"]

    trimmed_non_system = non_system[-KEEP_RECENT:]

    trimmed = system_messages + trimmed_non_system

    logger.debug(
        "context_trimmed",
        original_length=len(model_input),
        trimmed_length=len(trimmed),
    )

    return trimmed


# ── Handoff input filter ───────────────────────────────────────────────────────

def clean_handoff_filter(
    ctx: RunContextWrapper[AppContext],
    model_input: list[Any],
) -> list[Any]:
    """
    RunConfig.handoff_input_filter — cleans the conversation history
    before it is passed to ValidatorSentinel on handoff.

    ValidatorSentinel only needs:
      - The user's original question.
      - The draft answer from NEXUS.
      - Source citations from tool call results.

    Everything else (intermediate tool calls, memory reads) is stripped.
    This keeps ValidatorSentinel's context tight and prevents it from
    being distracted by scaffolding noise.
    """
    kept: list[Any] = []
    for msg in model_input:
        role = getattr(msg, "role", None)
        # Keep system, user, and final assistant messages only
        if role in ("system", "user", "assistant"):
            kept.append(msg)
    return kept


def build_nexus(
    data_pilot: Agent[AppContext],
    web_sentinel: Agent[AppContext],
    memory_ledger: Agent[AppContext],
    tavily_harvester: Agent[AppContext],
) -> Agent[AppContext]:
    """
    Construct and return the NEXUS orchestrator agent.

    Args:
        data_pilot:        Built DataPilot agent (from data_pilot.py).
        web_sentinel:      Built WebSentinel agent (from web_sentinel.py).
        memory_ledger:     Built MemoryLedger agent (from memory_ledger.py).
        tavily_harvester:  Built TavilyHarvester agent (from tavily_harvester.py).

    Returns:
        Fully configured NEXUS Agent with tools and handoffs wired up.

    The caller (app_runner.py) is responsible for:
        - Wrapping this in Runner.run() with the correct RunConfig.
        - Attaching guardrails (added in Batch 4).
        - Attaching the SQLiteSession (added in Batch 6).
    """
    validator_sentinel = build_validator_sentinel()

    return Agent[AppContext](
        name="NEXUS",
        instructions=_SYSTEM_PROMPT,
        model=LitellmModel(model=settings.primary_model),
        tools=[
            # Sub-agents exposed as tools — agent.as_tool() SDK primitive
            data_pilot.as_tool(
                tool_name="employee_data_lookup",
                tool_description=(
                    "Query the employee database. Use for: finding employees by name, "
                    "retrieving their department, office_location, age, hire_date. "
                    "Always use this when the user mentions a person's name. "
                    "Pass a plain-English description of what to look up."
                ),
                max_turns=5,
            ),
            web_sentinel.as_tool(
                tool_name="news_weather_lookup",
                tool_description=(
                    "Retrieve news or weather from the knowledge base. "
                    "Always pass the exact canonical location string when looking up "
                    "weather (e.g. 'Mumbai, India', 'London, UK'). "
                    "Pass source_type='weather' for weather, 'news' for news."
                ),
                max_turns=5,
            ),
            memory_ledger.as_tool(
                tool_name="memory_context",
                tool_description=(
                    "Read or write session memory. "
                    "Call with action='read' at the start of each turn to restore "
                    "prior conversation context. "
                    "Call with action='write' after resolving a query to persist "
                    "last_employee_lookup, last_location_lookup, and recent_queries."
                ),
                max_turns=3,
            ),
            tavily_harvester.as_tool(
                tool_name="live_refresh",
                tool_description=(
                    "Trigger a live Tavily web fetch for a specific location. "
                    "Use ONLY when news_weather_lookup returns error='DATA_STALE' "
                    "or total_retrieved=0. "
                    "Pass the exact canonical location to refresh, e.g. 'Mumbai, India'."
                ),
                max_turns=8,
            ),
        ],
        handoffs=[
            # Every draft answer is handed off to ValidatorSentinel before delivery
            handoff(
                validator_sentinel,
                on_handoff=_on_handoff_to_validator,
            ),
        ],
        input_guardrails=[
            pii_and_injection_guardrail,
            sensitive_query_guardrail,
        ],
        output_guardrails=[
            data_leakage_guardrail,
            hallucination_safety_guardrail,
        ],
        model_settings=ModelSettings(
            temperature=0.1,        # slight creativity for natural language synthesis
            max_tokens=4096,
        ),
        reset_tool_choice=True,
    )
