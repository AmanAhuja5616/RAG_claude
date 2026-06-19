"""
ValidatorSentinel revision loop.

After NEXUS produces a draft answer and hands off to ValidatorSentinel,
this module interprets the ValidationReport and decides what to do:

  PASS   → return the final answer to the caller (app_runner.py)
  REVISE → inject the revision_guidance as a new user turn, re-run NEXUS
           (up to settings.max_revision_loops times)
  REJECT → escalate to HumanGate

The revision loop is NOT recursive — it uses a simple for-loop so the call
stack stays flat and the loop count is always deterministic.

SDK primitives used:
    Runner.run()  — re-runs NEXUS with injected guidance
    RunContextWrapper[AppContext].context.next_revision()  — tracks attempt
    ValidationReport  — Pydantic output from ValidatorSentinel
"""
from __future__ import annotations

from typing import Any

import structlog
from agents import Agent, RunConfig, Runner, RunHooks

from agents.context import AppContext
from agents.human_gate import should_trigger_human_gate, prompt_human_cli, ApprovalRequest
from config.settings import settings
from models.schemas import ValidationReport

logger = structlog.get_logger(__name__)


def _extract_validation_report(run_result: Any) -> ValidationReport | None:
    """
    Extract a ValidationReport from the RunResult.

    ValidatorSentinel is registered with output_type=ValidationReport, so
    the final output of the run is the report when ValidatorSentinel was
    the last agent to respond.

    Returns None if the output cannot be parsed as a ValidationReport
    (e.g. the run ended on NEXUS without handing off).
    """
    output = run_result.final_output
    if isinstance(output, ValidationReport):
        return output

    # Sometimes the SDK returns a dict when output_type is Pydantic
    if isinstance(output, dict):
        try:
            return ValidationReport(**output)
        except Exception:
            pass

    return None


def _build_revision_prompt(
    original_query: str,
    revision_guidance: str,
    attempt: int,
) -> str:
    """
    Build the injected user message for a REVISE loop.

    Clearly signals to NEXUS that this is a correction request, not a new
    query, and includes the specific guidance from ValidatorSentinel.
    """
    return (
        f"[REVISION REQUEST — attempt {attempt + 1}]\n"
        f"Original question: {original_query}\n\n"
        f"ValidatorSentinel returned REVISE with this guidance:\n"
        f"{revision_guidance}\n\n"
        "Please correct your answer exactly as instructed above. "
        "Re-run the necessary tools, fix the cited sources, and hand off "
        "to ValidatorSentinel again."
    )


async def run_with_revision_loop(
    nexus_agent: Agent[AppContext],
    user_input: str,
    context: AppContext,
    run_config: RunConfig,
    hooks: RunHooks,
    session: Any,
    runner_kwargs: dict,
) -> tuple[str, ValidationReport | None]:
    """
    Run NEXUS with ValidatorSentinel revision loop.

    Orchestrates:
      1. Initial run (NEXUS → ValidatorSentinel via handoff).
      2. If REVISE: inject guidance, increment revision counter, retry.
      3. If REJECT or max loops exceeded: trigger HumanGate.
      4. If PASS: return the final answer.

    Args:
        nexus_agent:   The fully configured NEXUS agent.
        user_input:    The user's natural language query.
        context:       AppContext for this turn.
        run_config:    RunConfig (primary or fallback).
        hooks:         SystemRunHooks instance.
        session:       SQLiteSession for persistent memory.
        runner_kwargs: Extra kwargs for Runner.run() (e.g. max_turns).

    Returns:
        (final_answer: str, report: ValidationReport | None)
        final_answer is the validated, grounded response to show the user.
    """
    context.current_query = user_input
    context.reset_revision()

    max_loops = settings.max_revision_loops
    last_result = None
    last_report: ValidationReport | None = None
    current_input = user_input

    for attempt in range(max_loops + 1):   # +1 for the initial run
        logger.info(
            "revision_loop_attempt",
            user_id=context.user_id,
            attempt=attempt,
            max_loops=max_loops,
            input_preview=current_input[:80],
        )

        try:
            last_result = await Runner.run(
                nexus_agent,
                current_input,
                context=context,
                run_config=run_config,
                hooks=hooks,
                session=session,
                **runner_kwargs,
            )
        except Exception as exc:
            logger.error(
                "revision_loop_runner_error",
                user_id=context.user_id,
                attempt=attempt,
                error=str(exc),
            )
            raise

        # ── Parse ValidatorSentinel output ─────────────────────────────────────
        last_report = _extract_validation_report(last_result)

        if last_report is None:
            # Run ended without ValidatorSentinel — extract raw output as answer
            logger.warning(
                "revision_loop_no_validation_report",
                user_id=context.user_id,
                output_type=type(last_result.final_output).__name__,
            )
            answer = _extract_text_answer(last_result)
            return answer, None

        verdict = last_report.verdict
        logger.info(
            "revision_loop_verdict",
            user_id=context.user_id,
            attempt=attempt,
            verdict=verdict,
            score=last_report.groundedness_score,
            flags=last_report.hallucination_flags,
        )

        # ── PASS — deliver the answer ──────────────────────────────────────────
        if verdict == "PASS":
            answer = _extract_text_answer(last_result)
            logger.info(
                "revision_loop_passed",
                user_id=context.user_id,
                score=last_report.groundedness_score,
                attempts=attempt + 1,
            )
            return answer, last_report

        # ── REJECT — escalate to HumanGate ────────────────────────────────────
        if verdict == "REJECT":
            logger.warning(
                "revision_loop_rejected",
                user_id=context.user_id,
                guidance=last_report.revision_guidance,
            )
            answer = await _handle_human_gate(
                reason=last_report.revision_guidance or "ValidatorSentinel issued REJECT.",
                context_data={
                    "query": user_input,
                    "score": last_report.groundedness_score,
                    "flags": last_report.hallucination_flags,
                },
            )
            return answer, last_report

        # ── REVISE — inject guidance and loop ─────────────────────────────────
        if attempt >= max_loops:
            logger.warning(
                "revision_loop_max_attempts_reached",
                user_id=context.user_id,
                max_loops=max_loops,
            )
            # Escalate after max revision loops exhausted
            answer = await _handle_human_gate(
                reason=(
                    f"Answer failed validation after {max_loops} revision attempts. "
                    f"Last guidance: {last_report.revision_guidance}"
                ),
                context_data={
                    "query": user_input,
                    "score": last_report.groundedness_score,
                    "flags": last_report.hallucination_flags,
                },
            )
            return answer, last_report

        # Build revised prompt and continue
        context.next_revision()
        current_input = _build_revision_prompt(
            original_query=user_input,
            revision_guidance=last_report.revision_guidance or "Improve accuracy and add citations.",
            attempt=attempt,
        )

    # Should never reach here, but guard anyway
    answer = _extract_text_answer(last_result) if last_result else "Unable to generate a validated answer."
    return answer, last_report


def _extract_text_answer(run_result: Any) -> str:
    """
    Extract the final text answer from a RunResult.

    Handles:
    - String output (most common for NEXUS)
    - ValidationReport output (from ValidatorSentinel — not the answer itself)
    - Dict output
    - Other Pydantic models
    """
    output = run_result.final_output

    if isinstance(output, str):
        return output

    if isinstance(output, ValidationReport):
        # ValidatorSentinel gave us the report — the actual answer is in
        # the last assistant message before the handoff
        messages = getattr(run_result, "new_items", []) or []
        for item in reversed(messages):
            role = getattr(item, "role", None)
            content = getattr(item, "content", None)
            if role == "assistant" and isinstance(content, str) and content.strip():
                return content
        return "Answer validated but text could not be extracted. Please try again."

    if isinstance(output, dict):
        return str(output)

    if hasattr(output, "model_dump"):
        return str(output.model_dump())

    return str(output)


async def _handle_human_gate(
    reason: str,
    context_data: dict,
) -> str:
    """
    Display the HumanGate approval prompt and return a response string.

    In CLI mode this prompts the user interactively.
    In API mode this would send a webhook / callback (future extension).

    Returns a string message to show the user regardless of the decision.
    """
    request = ApprovalRequest(
        tool_call_id="revision_loop_escalation",
        tool_name="HumanGate",
        reason=reason,
        context_data=context_data,
    )

    decision = await prompt_human_cli(request)

    if decision.approved:
        return (
            "A human reviewer has been notified and will follow up. "
            "Your query has been escalated for manual review."
        )
    else:
        return (
            "The request was declined at the human review stage. "
            f"Reason: {decision.reviewer_note or 'Not specified'}. "
            "Please rephrase your question or contact support."
        )
