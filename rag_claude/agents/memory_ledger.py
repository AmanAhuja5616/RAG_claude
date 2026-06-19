"""
MemoryLedger — Context and Preference Agent.

Reads and writes per-user session context so that NEXUS can resolve
follow-up questions like "what department is she in?" or "and in London?".

Exposed to NEXUS as a tool via:
    memory_ledger.as_tool(tool_name="memory_context", ...)

Uses gpt-4o-mini (lightweight) because session reads/writes are simple
and do not require a powerful model.

SDK primitives used:
    Agent  (lightweight, no output_type — returns plain text summary)
    @function_tool: session_read_tool, session_write_tool
"""
from __future__ import annotations

import structlog
from agents import Agent, ModelSettings
from openai import AsyncOpenAI

from agents.context import AppContext
from config.settings import settings
from tools.session_tools import session_read_tool, session_write_tool

logger = structlog.get_logger(__name__)

_SYSTEM_PROMPT = """\
You are MemoryLedger, a session memory manager.

Your only job is to read and write session context using the tools provided.

When called with action="read":
  - Call session_read_tool and return the full SessionContext as JSON.

When called with action="write" and provided values:
  - Call session_write_tool with the provided values.
  - Return {"success": true, "updated": [...fields updated...]}.

Never fabricate session data. Never answer questions about employees or weather.
Only read and write what the tools return.
"""


def build_memory_ledger() -> Agent[AppContext]:
    """
    Construct and return the MemoryLedger agent.

    Called once at application startup in app_runner.py.
    The returned agent is wrapped as a tool for NEXUS:
        memory_ledger.as_tool(tool_name="memory_context", max_turns=3)
    """
    # MemoryLedger uses the lightweight model — session ops are trivial
    from agents.models.openai_provider import OpenAIProvider

    return Agent[AppContext](
        name="MemoryLedger",
        instructions=_SYSTEM_PROMPT,
        model=settings.lightweight_model,          # gpt-4o-mini
        tools=[
            session_read_tool,
            session_write_tool,
        ],
        model_settings=ModelSettings(
            temperature=0.0,
            max_tokens=512,
        ),
        reset_tool_choice=True,
    )
