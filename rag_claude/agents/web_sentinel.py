"""
WebSentinel — RAG Retrieval Agent.

Searches the ChromaDB vector store for news and weather, triggers live
Tavily refresh when data is stale, and returns cited RAGRetrievalResult.

Exposed to NEXUS as a tool via:
    web_sentinel.as_tool(tool_name="news_weather_lookup", ...)

SDK primitives used:
    Agent(output_type=RAGRetrievalResult)
    @function_tool: vector_search_tool, embed_and_store_tool, tavily_search_tool
"""
from __future__ import annotations

from pathlib import Path

import structlog
from agents import Agent, ModelSettings
from agents.extensions.models.litellm_model import LitellmModel

from agents.context import AppContext
from config.settings import settings
from models.schemas import RAGRetrievalResult
from tools.tavily_tools import location_mapper_tool, tavily_search_tool
from tools.vector_tools import embed_and_store_tool, vector_search_tool

logger = structlog.get_logger(__name__)

_PROMPT_PATH = Path(__file__).parent / "prompts" / "web_sentinel_system.txt"
_SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")


def build_web_sentinel() -> Agent[AppContext]:
    """
    Construct and return the WebSentinel agent.

    Called once at application startup in app_runner.py.
    The returned agent is wrapped as a tool for NEXUS:
        web_sentinel.as_tool(tool_name="news_weather_lookup", max_turns=5)
    """
    return Agent[AppContext](
        name="WebSentinel",
        instructions=_SYSTEM_PROMPT,
        model=LitellmModel(model=settings.primary_model),
        tools=[
            vector_search_tool,
            embed_and_store_tool,
            tavily_search_tool,
            location_mapper_tool,
        ],
        model_settings=ModelSettings(
            temperature=0.0,
            max_tokens=2048,
        ),
        output_type=RAGRetrievalResult,
        reset_tool_choice=True,
    )
