"""
Session tools for MemoryLedger agent.

These tools read from and write to the per-user session context stored in
AppContext.current_query_metadata. In Batch 6, this will be backed by the
SQLiteSession persistent store.

The tools allow MemoryLedger to:
  - Persist user preferences (e.g. preferred location, display format).
  - Track recent query history (last 5 queries).
  - Remember the last employee and location looked up, so follow-up
    questions like "and what department is she in?" resolve correctly.
"""
from __future__ import annotations

from typing import Any

import structlog
from agents import RunContextWrapper, function_tool

from agents.context import AppContext
from models.schemas import SessionContext

logger = structlog.get_logger(__name__)

# Maximum number of recent queries to retain in the session
_MAX_RECENT_QUERIES = 5


@function_tool(strict_mode=True)
async def session_read_tool(
    ctx: RunContextWrapper[AppContext],
) -> dict[str, Any]:
    """
    Read the current user's session context.

    Returns the full SessionContext for the current user, including:
      - user_id
      - preferences (dict of user-set preferences)
      - recent_queries (last up to 5 queries)
      - last_employee_lookup (name of the last employee queried)
      - last_location_lookup (last canonical location used)

    Use this at the start of each turn to restore context from prior turns.
    """
    logger.info("session_read_tool_called", user_id=ctx.context.user_id)

    meta = ctx.context.current_query_metadata

    session_ctx = SessionContext(
        user_id=ctx.context.user_id,
        preferences=meta.get("preferences", {}),
        recent_queries=meta.get("recent_queries", []),
        last_employee_lookup=meta.get("last_employee_lookup"),
        last_location_lookup=meta.get("last_location_lookup"),
    )

    logger.info(
        "session_read_tool_success",
        user_id=ctx.context.user_id,
        recent_queries_count=len(session_ctx.recent_queries),
        last_employee=session_ctx.last_employee_lookup,
        last_location=session_ctx.last_location_lookup,
    )

    return session_ctx.model_dump()


@function_tool(strict_mode=True)
async def session_write_tool(
    ctx: RunContextWrapper[AppContext],
    last_employee_lookup: str | None,
    last_location_lookup: str | None,
    new_query: str | None,
    preference_key: str | None,
    preference_value: str | None,
) -> dict[str, Any]:
    """
    Update the current user's session context.

    Call this after completing a query to persist information that will
    help answer follow-up questions in the same conversation.

    Args:
        last_employee_lookup: Name of the employee just looked up, e.g.
                              "Raghav Sharma". Pass null to leave unchanged.
        last_location_lookup: Canonical location just used, e.g.
                              "Mumbai, India". Pass null to leave unchanged.
        new_query:            The current user query string to append to
                              recent_queries history. Pass null to skip.
        preference_key:       A user preference key to set, e.g.
                              "display_salary". Pass null to skip.
        preference_value:     Value for preference_key, e.g. "false".
                              Required if preference_key is set.

    Returns:
        {"success": true, "updated_fields": [...]}
    """
    logger.info(
        "session_write_tool_called",
        user_id=ctx.context.user_id,
        last_employee=last_employee_lookup,
        last_location=last_location_lookup,
    )

    meta = ctx.context.current_query_metadata
    updated_fields: list[str] = []

    # ── Update last employee ───────────────────────────────────────────────────
    if last_employee_lookup is not None:
        meta["last_employee_lookup"] = last_employee_lookup
        updated_fields.append("last_employee_lookup")

    # ── Update last location ───────────────────────────────────────────────────
    if last_location_lookup is not None:
        meta["last_location_lookup"] = last_location_lookup
        updated_fields.append("last_location_lookup")

    # ── Append to recent queries (rolling window) ──────────────────────────────
    if new_query:
        recent: list[str] = meta.get("recent_queries", [])
        recent.append(new_query)
        # Keep only the last N queries
        meta["recent_queries"] = recent[-_MAX_RECENT_QUERIES:]
        updated_fields.append("recent_queries")

    # ── Set a user preference ──────────────────────────────────────────────────
    if preference_key is not None and preference_value is not None:
        prefs: dict[str, str] = meta.get("preferences", {})
        prefs[preference_key] = preference_value
        meta["preferences"] = prefs
        updated_fields.append(f"preferences.{preference_key}")

    # Write back to context (mutations are visible to all subsequent tools
    # in this run because AppContext is passed by reference)
    ctx.context.current_query_metadata = meta

    logger.info(
        "session_write_tool_success",
        user_id=ctx.context.user_id,
        updated_fields=updated_fields,
    )

    return {"success": True, "updated_fields": updated_fields}
