"""
TavilyHarvester — Data Ingestion Agent.

Fetches live news and weather from Tavily, normalises locations to the
canonical 15 cities, and upserts into ChromaDB.

Two modes:
  1. STARTUP — run at application startup to pre-populate ChromaDB with
     weather for all 15 cities + 10 news articles.
  2. ON-DEMAND — exposed as a tool for NEXUS when WebSentinel detects
     stale data for a specific location.

Exposed to NEXUS as a tool via:
    tavily_harvester.as_tool(tool_name="live_refresh", ...)

SDK primitives used:
    Agent
    @function_tool: tavily_search_tool, embed_and_store_tool, location_mapper_tool
"""
from __future__ import annotations

from pathlib import Path

import structlog
from agents import Agent, ModelSettings
from agents.extensions.models.litellm_model import LitellmModel

from agents.context import AppContext
from config.settings import settings
from tools.tavily_tools import location_mapper_tool, tavily_search_tool
from tools.vector_tools import embed_and_store_tool

logger = structlog.get_logger(__name__)

_PROMPT_PATH = Path(__file__).parent / "prompts" / "tavily_harvester_system.txt"
_SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")


def build_tavily_harvester() -> Agent[AppContext]:
    """
    Construct and return the TavilyHarvester agent.

    The agent uses gpt-4o-mini because ingestion is mechanical — no
    reasoning required, just systematic looping over 15 locations.

    At startup, call this agent via Runner.run() with the instruction:
        "Run the full startup ingestion workflow for all 15 locations."

    For on-demand refresh by NEXUS:
        tavily_harvester.as_tool(
            tool_name="live_refresh",
            tool_description="Fetch fresh weather/news for a specific location.",
            max_turns=8,
        )
    """
    return Agent[AppContext](
        name="TavilyHarvester",
        instructions=_SYSTEM_PROMPT,
        model=settings.lightweight_model,          # gpt-4o-mini
        tools=[
            tavily_search_tool,
            embed_and_store_tool,
            location_mapper_tool,
        ],
        model_settings=ModelSettings(
            temperature=0.0,
            max_tokens=4096,    # startup run is long — needs room
        ),
        reset_tool_choice=True,
    )
