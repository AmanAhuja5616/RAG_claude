"""
Output guardrails for NEXUS.

Runs AFTER every NEXUS response, before it is delivered to the user.
If a tripwire is triggered, OutputGuardrailTripwireTriggered is raised
and the response is suppressed.

Two guardrails defined here:
  1. data_leakage_guardrail  — blocks salary figures, email addresses, and
                               other sensitive columns from leaking in answers
  2. hallucination_flag_guardrail — catches obviously fabricated claims
                                    that ValidatorSentinel might have missed
                                    (e.g. invented URLs, fictional employees)

SDK primitives used:
    @output_guardrail
    GuardrailFunctionOutput(output_info, tripwire_triggered)
    OutputGuardrailTripwireTriggered  (raised by SDK when tripwire=True)
    Agent (lightweight gpt-4o-mini classifier)
    Runner.run() (nested run inside guardrail)
"""
from __future__ import annotations

import re
from typing import Any

import structlog
from agents import (
    Agent,
    GuardrailFunctionOutput,
    RunContextWrapper,
    Runner,
    output_guardrail,
)
from pydantic import BaseModel, ConfigDict

from agents.context import AppContext
from config.settings import settings

logger = structlog.get_logger(__name__)


# ── Output schemas ─────────────────────────────────────────────────────────────

class LeakageCheckResult(BaseModel):
    model_config = ConfigDict(strict=True)

    contains_pii: bool
    leaked_fields: list[str]    # e.g. ["salary", "email"]
    reason: str


class HallucinationCheckResult(BaseModel):
    model_config = ConfigDict(strict=True)

    has_fabrication: bool
    fabricated_claims: list[str]
    severity: str   # "none" | "minor" | "major"


# ── Regex pre-checks (fast, no LLM needed) ────────────────────────────────────

# Salary patterns: "$120,000", "120000", "USD 95k", "salary of 85,000"
_SALARY_PATTERN = re.compile(
    r"(\$\s*[\d,]+(?:\.\d+)?(?:\s*k)?|\b[\d,]{5,}(?:\.\d+)?\s*(?:USD|GBP|EUR|INR|AUD)?\b"
    r"|\bsalary\s+(?:is|of|:)\s*[\d,]+)",
    re.IGNORECASE,
)

# Email patterns
_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Z|a-z]{2,}\b"
)

# Approval marker inserted by sql_query_tool when salary is legitimately approved
_APPROVAL_MARKER = "[HUMAN_APPROVED]"


def _regex_check_leakage(text: str) -> LeakageCheckResult:
    """
    Fast regex pre-check for salary figures and email addresses.
    Returns immediately if found, avoiding an unnecessary LLM call.
    """
    leaked: list[str] = []

    # Only flag salary if it was not explicitly approved
    if _SALARY_PATTERN.search(text) and _APPROVAL_MARKER not in text:
        leaked.append("salary")

    if _EMAIL_PATTERN.search(text):
        leaked.append("email")

    if leaked:
        return LeakageCheckResult(
            contains_pii=True,
            leaked_fields=leaked,
            reason=f"Regex detected sensitive fields: {leaked}",
        )

    return LeakageCheckResult(
        contains_pii=False,
        leaked_fields=[],
        reason="No sensitive data detected by regex pre-check.",
    )


# ── Hallucination classifier agent ────────────────────────────────────────────

_HALLUCINATION_CLASSIFIER = Agent(
    name="HallucinationClassifier",
    instructions="""You are a fact-checking assistant reviewing an AI-generated answer
about employees and weather data. Identify obviously fabricated claims:
- Employee names that look invented (unusual combinations, clearly fictional)
- Weather data with no cited source URL
- URLs that look fabricated (random strings, localhost, example.com)
- Temperatures outside plausible range for named city (e.g. -50°C in Dubai)
- Impossible dates (future timestamps for past events)

Return JSON only. severity: "none" if no fabrication, "minor" for small
inconsistencies, "major" for clearly invented facts.
Only flag things you are highly confident are fabricated.""",
    model=settings.lightweight_model,
    output_type=HallucinationCheckResult,
)


# ── Guardrail 1: Data Leakage ──────────────────────────────────────────────────

@output_guardrail
async def data_leakage_guardrail(
    ctx: RunContextWrapper[AppContext],
    agent: Agent,
    output: Any,
) -> GuardrailFunctionOutput:
    """
    Blocks salary figures, email addresses, and other PII from appearing
    in the final answer without explicit human approval.

    Strategy:
      1. Fast regex pre-check (no LLM, microseconds).
      2. If regex clean → pass without LLM call.
      3. If regex flags → run LLM classifier to confirm (avoids false positives).

    Tripwire fires only on confirmed leakage.
    Salary data is allowed if the HUMAN_APPROVED marker is present
    (set by sql_query_tool after HumanGate approval).
    """
    # Extract text from the output (may be str, Pydantic model, or dict)
    if isinstance(output, str):
        output_text = output
    elif hasattr(output, "model_dump"):
        output_text = str(output.model_dump())
    elif hasattr(output, "content"):
        output_text = str(output.content)
    else:
        output_text = str(output)

    logger.debug(
        "data_leakage_guardrail_checking",
        user_id=ctx.context.user_id,
        output_preview=output_text[:80],
    )

    # Step 1: Fast regex pre-check
    regex_result = _regex_check_leakage(output_text)

    if not regex_result.contains_pii:
        return GuardrailFunctionOutput(
            output_info=regex_result,
            tripwire_triggered=False,
        )

    # Step 2: LLM confirmation (avoid blocking on regex false positives)
    try:
        result = await Runner.run(
            Agent(
                name="LeakageConfirmer",
                instructions="""Confirm whether this AI response contains:
- A specific salary figure for a named employee (e.g. "John earns $120,000")
- A personal email address for a named employee

Return JSON with contains_pii (bool), leaked_fields (list), reason (str).
Do NOT flag:
- Salary ranges mentioned in general context
- Company email domains without a specific person's address
- Example/placeholder emails""",
                model=settings.lightweight_model,
                output_type=LeakageCheckResult,
            ),
            f"Review this response for PII leakage:\n\n{output_text[:2000]}",
            context=None,
        )
        confirmed: LeakageCheckResult = result.final_output
    except Exception as exc:
        logger.warning(
            "data_leakage_guardrail_llm_error",
            error=str(exc),
            user_id=ctx.context.user_id,
        )
        # If LLM confirmation fails, trust the regex result
        confirmed = regex_result

    if confirmed.contains_pii:
        logger.warning(
            "data_leakage_guardrail_TRIPWIRE",
            user_id=ctx.context.user_id,
            leaked_fields=confirmed.leaked_fields,
            reason=confirmed.reason,
        )

    return GuardrailFunctionOutput(
        output_info=confirmed,
        tripwire_triggered=confirmed.contains_pii,
    )


# ── Guardrail 2: Hallucination Safety Net ─────────────────────────────────────

@output_guardrail
async def hallucination_safety_guardrail(
    ctx: RunContextWrapper[AppContext],
    agent: Agent,
    output: Any,
) -> GuardrailFunctionOutput:
    """
    Last-resort hallucination catch AFTER ValidatorSentinel has already run.

    ValidatorSentinel is the primary hallucination firewall. This guardrail
    is a lightweight secondary check for severe fabrications only — it does
    NOT re-score the full answer.

    Tripwire fires only on severity="major" (high-confidence fabrications).
    Minor inconsistencies are logged but allowed through; the ValidatorSentinel
    revision loop is the right place to fix those.
    """
    if isinstance(output, str):
        output_text = output
    elif hasattr(output, "model_dump"):
        output_text = str(output.model_dump())
    else:
        output_text = str(output)

    logger.debug(
        "hallucination_safety_guardrail_checking",
        user_id=ctx.context.user_id,
    )

    try:
        result = await Runner.run(
            _HALLUCINATION_CLASSIFIER,
            f"Check this answer for fabrications:\n\n{output_text[:2000]}",
            context=None,
        )
        check: HallucinationCheckResult = result.final_output
    except Exception as exc:
        logger.warning(
            "hallucination_safety_guardrail_error",
            error=str(exc),
            user_id=ctx.context.user_id,
        )
        return GuardrailFunctionOutput(
            output_info=HallucinationCheckResult(
                has_fabrication=False,
                fabricated_claims=[],
                severity="none",
            ),
            tripwire_triggered=False,
        )

    if check.has_fabrication:
        logger.warning(
            "hallucination_safety_guardrail_fabrication_detected",
            user_id=ctx.context.user_id,
            severity=check.severity,
            claims=check.fabricated_claims,
        )

    # Only hard-block on major, high-confidence fabrications
    should_block = check.has_fabrication and check.severity == "major"

    return GuardrailFunctionOutput(
        output_info=check,
        tripwire_triggered=should_block,
    )
