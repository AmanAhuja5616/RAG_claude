"""
ValidatorSentinel — Hallucination Critic Agent.

Receives NEXUS draft answers via handoff and scores them for groundedness.
Returns a ValidationReport with verdict PASS / REVISE / REJECT.

This agent is NEVER exposed as a tool. It only receives control via handoff:
    handoff(validator_sentinel, on_handoff=log_handoff_event)

NEXUS hands off after composing a draft answer. ValidatorSentinel scores it
and either:
  - PASS  → returns the answer to the user (via the runner)
  - REVISE → the revision_loop.py re-runs NEXUS with guidance (max 2 loops)
  - REJECT → escalates to HumanGate

SDK primitives used:
    Agent(output_type=ValidationReport)
    handoff — target of NEXUS handoff
"""
from __future__ import annotations

from pathlib import Path

import structlog
from agents import Agent, ModelSettings

from agents.context import AppContext
from config.settings import settings
from models.schemas import ValidationReport

logger = structlog.get_logger(__name__)

_PROMPT_PATH = Path(__file__).parent / "prompts" / "validator_sentinel_system.txt"
_SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")


def build_validator_sentinel() -> Agent[AppContext]:
    """
    Construct and return the ValidatorSentinel agent.

    Uses gpt-4o (not Claude) — structured critique benefits from a reliable
    JSON-mode model and avoids burning Claude tokens on validation.

    The agent is registered as a handoff target in nexus.py:
        handoff(validator_sentinel, on_handoff=log_handoff_event)
    """
    return Agent[AppContext](
        name="ValidatorSentinel",
        instructions=_SYSTEM_PROMPT,
        model=settings.fallback_model,             # gpt-4o
        model_settings=ModelSettings(
            temperature=0.0,        # deterministic scoring
            max_tokens=1024,
        ),
        output_type=ValidationReport,
        reset_tool_choice=True,
    )
