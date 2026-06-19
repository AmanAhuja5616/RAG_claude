"""
Agent-level integration tests.

Tests agent construction, output_type enforcement, and tool wiring without
making live LLM or API calls. All external calls are mocked.

Tests:
  - All 5 builder functions produce correctly configured Agent objects
  - NEXUS has the correct tools, handoffs, guardrails wired
  - DataPilot output_type is EmployeeQueryResult
  - ValidatorSentinel output_type is ValidationReport
  - AppContext dataclass has all required fields
  - Fallback handler selects correct RunConfig
"""
from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from agents import Agent
from models.schemas import EmployeeQueryResult, RAGRetrievalResult, ValidationReport
from agents.context import AppContext


# ─────────────────────────────────────────────────────────────────────────────
# AppContext tests
# ─────────────────────────────────────────────────────────────────────────────

class TestAppContext:

    def test_creates_with_required_fields(self):
        ctx = AppContext(user_id="alice", session_id="user_alice")
        assert ctx.user_id == "alice"
        assert ctx.session_id == "user_alice"

    def test_defaults_are_correct(self):
        ctx = AppContext(user_id="bob", session_id="user_bob")
        assert ctx.model_fallback_count == 0
        assert ctx.current_query == ""
        assert ctx.revision_attempt == 0
        assert ctx.current_query_metadata == {}
        assert ctx.chroma_collection_name == "rag_knowledge"

    def test_mark_fallback_increments(self):
        ctx = AppContext(user_id="carol", session_id="user_carol")
        ctx.mark_fallback()
        ctx.mark_fallback()
        assert ctx.model_fallback_count == 2

    def test_next_revision_increments(self):
        ctx = AppContext(user_id="dave", session_id="user_dave")
        ctx.next_revision()
        ctx.next_revision()
        assert ctx.revision_attempt == 2

    def test_reset_revision(self):
        ctx = AppContext(user_id="eve", session_id="user_eve")
        ctx.next_revision()
        ctx.next_revision()
        ctx.reset_revision()
        assert ctx.revision_attempt == 0


# ─────────────────────────────────────────────────────────────────────────────
# Agent construction tests (no LLM calls)
# ─────────────────────────────────────────────────────────────────────────────

class TestAgentConstruction:

    def test_data_pilot_builds(self):
        from agents.data_pilot import build_data_pilot
        agent = build_data_pilot()
        assert isinstance(agent, Agent)
        assert agent.name == "DataPilot"
        assert agent.output_type is EmployeeQueryResult

    def test_web_sentinel_builds(self):
        from agents.web_sentinel import build_web_sentinel
        agent = build_web_sentinel()
        assert isinstance(agent, Agent)
        assert agent.name == "WebSentinel"
        assert agent.output_type is RAGRetrievalResult

    def test_memory_ledger_builds(self):
        from agents.memory_ledger import build_memory_ledger
        agent = build_memory_ledger()
        assert isinstance(agent, Agent)
        assert agent.name == "MemoryLedger"

    def test_tavily_harvester_builds(self):
        from agents.tavily_harvester import build_tavily_harvester
        agent = build_tavily_harvester()
        assert isinstance(agent, Agent)
        assert agent.name == "TavilyHarvester"

    def test_validator_sentinel_builds(self):
        from agents.validator_sentinel import build_validator_sentinel
        agent = build_validator_sentinel()
        assert isinstance(agent, Agent)
        assert agent.name == "ValidatorSentinel"
        assert agent.output_type is ValidationReport

    def test_nexus_builds_with_all_tools(self):
        from agents.data_pilot import build_data_pilot
        from agents.web_sentinel import build_web_sentinel
        from agents.memory_ledger import build_memory_ledger
        from agents.tavily_harvester import build_tavily_harvester
        from agents.nexus import build_nexus

        data_pilot = build_data_pilot()
        web_sentinel = build_web_sentinel()
        memory_ledger = build_memory_ledger()
        tavily_harvester = build_tavily_harvester()

        nexus = build_nexus(data_pilot, web_sentinel, memory_ledger, tavily_harvester)

        assert isinstance(nexus, Agent)
        assert nexus.name == "NEXUS"

        # Verify all 4 tools are wired
        tool_names = [t.name for t in nexus.tools]
        assert "employee_data_lookup" in tool_names
        assert "news_weather_lookup" in tool_names
        assert "memory_context" in tool_names
        assert "live_refresh" in tool_names

    def test_nexus_has_validator_handoff(self):
        from agents.data_pilot import build_data_pilot
        from agents.web_sentinel import build_web_sentinel
        from agents.memory_ledger import build_memory_ledger
        from agents.tavily_harvester import build_tavily_harvester
        from agents.nexus import build_nexus

        nexus = build_nexus(
            build_data_pilot(),
            build_web_sentinel(),
            build_memory_ledger(),
            build_tavily_harvester(),
        )

        # NEXUS must have exactly one handoff target: ValidatorSentinel
        assert len(nexus.handoffs) == 1
        handoff_target = nexus.handoffs[0]
        # The handoff target agent name should be ValidatorSentinel
        target_agent = getattr(handoff_target, "agent", None) or getattr(handoff_target, "target_agent", None)
        if target_agent:
            assert target_agent.name == "ValidatorSentinel"

    def test_nexus_has_input_guardrails(self):
        from agents.data_pilot import build_data_pilot
        from agents.web_sentinel import build_web_sentinel
        from agents.memory_ledger import build_memory_ledger
        from agents.tavily_harvester import build_tavily_harvester
        from agents.nexus import build_nexus

        nexus = build_nexus(
            build_data_pilot(),
            build_web_sentinel(),
            build_memory_ledger(),
            build_tavily_harvester(),
        )

        assert len(nexus.input_guardrails) == 2
        assert len(nexus.output_guardrails) == 2

    def test_data_pilot_tools_present(self):
        from agents.data_pilot import build_data_pilot
        agent = build_data_pilot()
        tool_names = [t.name for t in agent.tools]
        assert "sql_query_tool" in tool_names
        assert "schema_inspector_tool" in tool_names

    def test_web_sentinel_tools_present(self):
        from agents.web_sentinel import build_web_sentinel
        agent = build_web_sentinel()
        tool_names = [t.name for t in agent.tools]
        assert "vector_search_tool" in tool_names
        assert "embed_and_store_tool" in tool_names
        assert "tavily_search_tool" in tool_names
        assert "location_mapper_tool" in tool_names


# ─────────────────────────────────────────────────────────────────────────────
# Fallback handler tests
# ─────────────────────────────────────────────────────────────────────────────

class TestFallbackHandler:

    def test_primary_run_config_uses_claude(self):
        from runner.fallback_handler import build_primary_run_config
        from config.settings import settings
        config = build_primary_run_config()
        assert config.model == settings.primary_model

    def test_fallback_run_config_uses_gpt4o(self):
        from runner.fallback_handler import build_fallback_run_config
        from config.settings import settings
        config = build_fallback_run_config()
        assert config.model == settings.fallback_model

    def test_retryable_detection_rate_limit(self):
        from runner.fallback_handler import _is_retryable
        exc = Exception("rate limit exceeded: 429 Too Many Requests")
        assert _is_retryable(exc) is True

    def test_retryable_detection_anthropic(self):
        from runner.fallback_handler import _is_retryable
        exc = Exception("anthropic API error: overloaded")
        assert _is_retryable(exc) is True

    def test_retryable_detection_litellm(self):
        from runner.fallback_handler import _is_retryable
        exc = Exception("litellm provider error")
        assert _is_retryable(exc) is True

    def test_non_retryable_guardrail_error(self):
        from runner.fallback_handler import _is_retryable
        exc = Exception("InputGuardrailTripwireTriggered: injection detected")
        assert _is_retryable(exc) is False

    def test_non_retryable_value_error(self):
        from runner.fallback_handler import _is_retryable
        exc = ValueError("invalid input")
        assert _is_retryable(exc) is False


# ─────────────────────────────────────────────────────────────────────────────
# Revision loop tests
# ─────────────────────────────────────────────────────────────────────────────

class TestRevisionLoop:

    def test_extract_text_answer_from_string(self):
        from runner.revision_loop import _extract_text_answer
        mock_result = MagicMock()
        mock_result.final_output = "This is the answer."
        answer = _extract_text_answer(mock_result)
        assert answer == "This is the answer."

    def test_extract_text_answer_from_pydantic(self):
        from runner.revision_loop import _extract_text_answer
        mock_result = MagicMock()
        mock_result.final_output = ValidationReport(
            groundedness_score=0.9,
            hallucination_flags=[],
            source_citations=["https://example.com"],
            verdict="PASS",
        )
        mock_result.new_items = [
            MagicMock(role="assistant", content="The weather in Mumbai is 32°C."),
        ]
        answer = _extract_text_answer(mock_result)
        assert "32°C" in answer or "Answer validated" in answer

    def test_build_revision_prompt_format(self):
        from runner.revision_loop import _build_revision_prompt
        prompt = _build_revision_prompt(
            original_query="What is the weather in Mumbai?",
            revision_guidance="Add a URL citation for the weather data.",
            attempt=0,
        )
        assert "REVISION REQUEST" in prompt
        assert "attempt 1" in prompt
        assert "Add a URL citation" in prompt
        assert "What is the weather in Mumbai?" in prompt
