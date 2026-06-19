"""
DataPilot — SQL Intelligence Agent.

Translates natural-language questions about employees into safe, parameterised
SQL queries and returns structured results from the Employee table.

Exposed to NEXUS as a tool via:
    data_pilot.as_tool(tool_name="employee_data_lookup", ...)

SDK primitives used:
    Agent(output_type=EmployeeQueryResult)
    tool_use_behavior=ToolsToFinalOutputFunction  (escalation detection)
    @function_tool: sql_query_tool, schema_inspector_tool
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import structlog
from agents import Agent, ModelSettings, RunContextWrapper
from agents.extensions.models.litellm_model import LitellmModel

from agents.context import AppContext
from config.settings import settings
from models.schemas import EmployeeQueryResult
from tools.sql_tools import schema_inspector_tool, sql_query_tool

logger = structlog.get_logger(__name__)

# ── Load system prompt ─────────────────────────────────────────────────────────
_PROMPT_PATH = Path(__file__).parent / "prompts" / "data_pilot_system.txt"
_SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")


def _should_stop_on_tool_output(
    ctx: RunContextWrapper[AppContext],
    tool_output: Any,
) -> Any:
    """
    ToolsToFinalOutputFunction: decides whether to stop and return the tool
    output as the final answer, or let the LLM continue.

    Rules:
    - If sql_query_tool signals escalation {"escalate": true}, let the LLM
      continue (it will call schema_inspector_tool or re-plan).
    - If sql_query_tool signals needs_human_approval, stop and return the
      sentinel — the runner will route this to HumanGate.
    - Otherwise return the tool output as the final answer.
    """
    from agents import FunctionToolResult, ToolsToFinalOutputResult

    if isinstance(tool_output, dict):
        if tool_output.get("escalate") is True:
            logger.info(
                "data_pilot_escalation_detected",
                reason=tool_output.get("reason", ""),
            )
            return ToolsToFinalOutputResult(is_final_output=False)

        if tool_output.get("needs_human_approval") is True:
            logger.info("data_pilot_human_approval_required")
            return ToolsToFinalOutputResult(
                is_final_output=True, final_output=tool_output
            )

    return ToolsToFinalOutputResult(is_final_output=True, final_output=tool_output)


def build_data_pilot() -> Agent[AppContext]:
    """
    Construct and return the DataPilot agent.

    Called once at application startup in app_runner.py.
    The returned agent is wrapped as a tool for NEXUS:
        data_pilot.as_tool(tool_name="employee_data_lookup", max_turns=5)
    """
    return Agent[AppContext](
        name="DataPilot",
        instructions=_SYSTEM_PROMPT,
        model=LitellmModel(model=settings.primary_model),
        tools=[
            sql_query_tool,
            schema_inspector_tool,
        ],
        model_settings=ModelSettings(
            temperature=0.0,        # deterministic SQL generation
            max_tokens=2048,
        ),
        output_type=EmployeeQueryResult,
        tool_use_behavior=_should_stop_on_tool_output,
        reset_tool_choice=True,     # prevents infinite tool-call loops
    )
