"""
HumanGate — Human-in-the-Loop approval wrapper.

This is NOT an LLM agent. It is a set of helpers that use the OpenAI Agents
SDK's needs_approval mechanism to pause execution and wait for a human
decision before sensitive tools are executed.

SDK primitives used:
    agent.as_tool(needs_approval=...)        — pauses before tool execution
    RunState / run_state.approve(tool_call_id)
    RunState / run_state.reject(tool_call_id, reason=...)

Trigger conditions (any of these routes through HumanGate):
    1. Query requests salary or email for a named employee.
    2. ValidatorSentinel returns verdict="REJECT" after 2 REVISE loops.
    3. Output guardrail tripwire fires (PII detected in output).
    4. User types "escalate to human" or "I want to speak to a human".

Usage in NEXUS (nexus.py):
    from agents.human_gate import needs_human_approval, prompt_human, resume_run

    # At tool-call time:
    if tool_output.get("needs_human_approval"):
        decision = await prompt_human(tool_output)
        if decision["approved"]:
            result = await resume_run(run_state, tool_call_id, approved=True)
        else:
            result = await resume_run(run_state, tool_call_id, approved=False,
                                       reason=decision["reason"])
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


# ── Approval request / response types ─────────────────────────────────────────

@dataclass
class ApprovalRequest:
    """
    Structured request sent to the human reviewer.

    Fields:
        tool_call_id:   SDK tool call ID needed to resume the run.
        tool_name:      Name of the tool awaiting approval.
        reason:         Human-readable explanation of why approval is needed.
        context_data:   Any relevant data to display to the reviewer
                        (e.g. the employee name and what data is requested).
    """
    tool_call_id: str
    tool_name: str
    reason: str
    context_data: dict[str, Any]


@dataclass
class ApprovalDecision:
    """
    Human reviewer's decision.

    Fields:
        approved:       True = allow the tool to execute; False = reject.
        reviewer_note:  Optional note recorded with the decision.
    """
    approved: bool
    reviewer_note: str = ""


# ── CLI approval prompt (used in cli/chat.py) ──────────────────────────────────

async def prompt_human_cli(request: ApprovalRequest) -> ApprovalDecision:
    """
    Display an approval prompt in the CLI and wait for user input.

    Called by the CLI runner when a HumanGate trigger fires.
    In a web application, this would be replaced by a UI callback.

    Returns:
        ApprovalDecision with approved=True or False based on user input.
    """
    from rich.console import Console
    from rich.panel import Panel

    console = Console()

    console.print(
        Panel(
            f"[bold yellow]⚠ HUMAN APPROVAL REQUIRED[/bold yellow]\n\n"
            f"[cyan]Tool:[/cyan] {request.tool_name}\n"
            f"[cyan]Reason:[/cyan] {request.reason}\n"
            f"[cyan]Context:[/cyan] {request.context_data}\n\n"
            "[bold]Type 'approve' or 'y' to allow, anything else to reject:[/bold]",
            border_style="yellow",
            title="HumanGate",
        )
    )

    try:
        response = input("> ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        response = "reject"

    approved = response in ("approve", "y", "yes")

    logger.info(
        "human_gate_decision",
        tool_name=request.tool_name,
        approved=approved,
        reviewer_note=response,
    )

    return ApprovalDecision(
        approved=approved,
        reviewer_note=response,
    )


# ── RunState resume helpers ────────────────────────────────────────────────────

async def approve_tool_call(run_state: Any, tool_call_id: str) -> None:
    """
    Resume a paused run by approving the pending tool call.

    Args:
        run_state:    The RunState object returned by Runner.run() when
                      needs_approval triggers.
        tool_call_id: The tool call ID to approve (from the interrupt).
    """
    logger.info("human_gate_approving", tool_call_id=tool_call_id)
    await run_state.approve(tool_call_id)


async def reject_tool_call(
    run_state: Any,
    tool_call_id: str,
    reason: str = "Rejected by human reviewer.",
) -> None:
    """
    Resume a paused run by rejecting the pending tool call.

    Args:
        run_state:    The RunState object.
        tool_call_id: The tool call ID to reject.
        reason:       Human-readable rejection reason returned to the agent.
    """
    logger.info(
        "human_gate_rejecting",
        tool_call_id=tool_call_id,
        reason=reason,
    )
    await run_state.reject(tool_call_id, reason=reason)


# ── Trigger detection ──────────────────────────────────────────────────────────

def should_trigger_human_gate(
    tool_output: dict[str, Any],
    verdict: str | None = None,
    user_message: str = "",
) -> tuple[bool, str]:
    """
    Determine whether the HumanGate should be triggered.

    Args:
        tool_output:  Output dict from the most recently executed tool.
        verdict:      ValidatorSentinel verdict string if available.
        user_message: The raw user message for intent detection.

    Returns:
        (should_trigger: bool, reason: str)
    """
    # Condition 1: Tool signals human approval needed (e.g. salary query)
    if tool_output.get("needs_human_approval"):
        return True, tool_output.get("reason", "Sensitive data requested.")

    # Condition 2: ValidatorSentinel issued a REJECT
    if verdict == "REJECT":
        return True, "ValidatorSentinel rejected the answer after maximum revision loops."

    # Condition 3: User explicitly requests escalation
    escalation_phrases = (
        "escalate to human",
        "speak to a human",
        "talk to a person",
        "human agent",
        "speak to someone",
    )
    lower_msg = user_message.lower()
    if any(phrase in lower_msg for phrase in escalation_phrases):
        return True, "User requested human escalation."

    return False, ""
