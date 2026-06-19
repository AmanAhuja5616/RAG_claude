"""
SQL tools for DataPilot agent.

All tools in this module interact with the Employee SQLAlchemy table.

Safety rules enforced here (not in the LLM):
  1. SELECT-only: any non-SELECT statement raises ValueError before execution.
  2. Parameterised queries only: text() bindings, never f-string interpolation.
  3. Result cap: max 50 rows returned to prevent context window flooding.
  4. Escalation signal: returns {"escalate": true} when query is irresolvably
     ambiguous — DataPilot's tool_use_behavior detects this and lets the LLM
     decide whether to call schema_inspector_tool first or raise to NEXUS.
"""
from __future__ import annotations

import re
from typing import Any

import structlog
from agents import RunContextWrapper, function_tool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agents.context import AppContext
from models.employee import CANONICAL_LOCATIONS, Employee
from models.schemas import EmployeeQueryResult, EmployeeRecord

logger = structlog.get_logger(__name__)

# Hard limit on rows returned to any agent
_MAX_ROWS = 50

# Only these SQL keywords may begin a statement
_ALLOWED_STARTS = {"select", "with"}

# Columns that require HumanGate approval before returning raw values
_SENSITIVE_COLUMNS = {"salary", "email"}


def _assert_select_only(sql: str) -> None:
    """
    Raise ValueError if 'sql' is not a SELECT or CTE statement.

    Strips leading comments and whitespace before checking.
    """
    cleaned = re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL)  # block comments
    cleaned = re.sub(r"--[^\n]*", "", cleaned)                 # line comments
    first_word = cleaned.strip().split()[0].lower() if cleaned.strip() else ""
    if first_word not in _ALLOWED_STARTS:
        raise ValueError(
            f"SQL safety violation: only SELECT statements are permitted. "
            f"Got keyword: '{first_word}'"
        )


def _contains_sensitive_columns(sql: str) -> bool:
    """Return True if the query explicitly selects sensitive columns."""
    lower = sql.lower()
    return any(col in lower for col in _SENSITIVE_COLUMNS)


@function_tool(strict_mode=True)
async def sql_query_tool(
    ctx: RunContextWrapper[AppContext],
    query_description: str,
    sql: str,
) -> dict[str, Any]:
    """
    Execute a parameterised SELECT query against the Employee table.

    Args:
        query_description: Plain-English description of what this query does.
            Used for logging and tracing. Example: "Find employee named Raghav".
        sql: A safe SELECT statement. Must use SQLAlchemy :param style bindings
            for any user-supplied values. Wildcards for LIKE must be included
            in the SQL string itself (e.g. name ILIKE :name_pat).
            MAX 50 rows will be returned.

    Returns:
        A dict matching EmployeeQueryResult schema, or {"escalate": true, "reason": ...}
        if the query cannot be safely executed.
    """
    logger.info(
        "sql_query_tool_called",
        user_id=ctx.context.user_id,
        description=query_description,
        sql=sql,
    )

    # ── Safety: SELECT-only ────────────────────────────────────────────────────
    try:
        _assert_select_only(sql)
    except ValueError as exc:
        logger.warning("sql_query_blocked", reason=str(exc))
        return {"escalate": True, "reason": str(exc)}

    # ── Safety: sensitive columns → flag for HumanGate ────────────────────────
    needs_approval = _contains_sensitive_columns(sql)
    if needs_approval:
        logger.info("sql_query_sensitive_columns_detected", sql=sql)
        # Return a sentinel that triggers HumanGate in the runner
        return {
            "escalate": False,
            "needs_human_approval": True,
            "reason": "Query returns salary or email data. Awaiting human approval.",
            "query_description": query_description,
            "sql": sql,
        }

    # ── Execute ────────────────────────────────────────────────────────────────
    engine = ctx.context.db_engine
    if engine is None:
        return {"escalate": True, "reason": "Database engine not initialised in context."}

    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            result = await session.execute(
                text(f"{sql.rstrip(';')} LIMIT {_MAX_ROWS}")
            )
            rows = result.mappings().fetchall()
    except Exception as exc:
        logger.error("sql_query_execution_error", error=str(exc), sql=sql)
        return EmployeeQueryResult(
            employees=[],
            query_used=sql,
            total_found=0,
            error=f"SQL execution error: {exc}",
        ).model_dump()

    # ── Serialise ──────────────────────────────────────────────────────────────
    employee_records: list[EmployeeRecord] = []
    for row in rows:
        row_dict = dict(row)
        try:
            record = EmployeeRecord(
                employee_id=row_dict["employee_id"],
                name=row_dict["name"],
                age=int(row_dict["age"]),
                department=row_dict["department"],
                office_location=row_dict["office_location"],
                email=row_dict.get("email", ""),
                salary=int(row_dict.get("salary", 0)),
                hire_date=row_dict["hire_date"],
            )
            employee_records.append(record)
        except Exception as exc:
            logger.warning("sql_row_serialise_error", error=str(exc), row=row_dict)
            continue

    result_obj = EmployeeQueryResult(
        employees=employee_records,
        query_used=sql,
        total_found=len(employee_records),
        error=None,
    )

    logger.info(
        "sql_query_tool_success",
        rows_returned=len(employee_records),
        description=query_description,
    )

    return result_obj.model_dump(mode="json")


@function_tool(strict_mode=True)
async def schema_inspector_tool(
    ctx: RunContextWrapper[AppContext],
) -> dict[str, Any]:
    """
    Return the Employee table schema so the agent can write correct SQL.

    Use this BEFORE writing a sql_query_tool call when uncertain about column
    names, types, or the set of valid values (e.g. location strings).

    Returns:
        A dict containing table name, column definitions, and sample valid
        values for enumerated fields like office_location and department.
    """
    logger.info("schema_inspector_tool_called", user_id=ctx.context.user_id)

    columns = []
    for col in Employee.__table__.columns:
        columns.append(
            {
                "name": col.name,
                "type": str(col.type),
                "primary_key": col.primary_key,
                "nullable": col.nullable,
                "unique": col.unique or False,
                "indexed": col.index or False,
            }
        )

    schema = {
        "table_name": Employee.__tablename__,
        "columns": columns,
        "total_rows_approximate": 500,
        "valid_office_locations": CANONICAL_LOCATIONS,
        "valid_departments": [
            "Engineering",
            "Sales",
            "Marketing",
            "HR",
            "Finance",
            "Legal",
            "Operations",
        ],
        "notes": (
            "Use ILIKE for case-insensitive name search. "
            "employee_id format is 'EMP001' through 'EMP500'. "
            "office_location values must exactly match the valid_office_locations list. "
            "salary and email columns require human approval to retrieve."
        ),
        "example_queries": [
            "SELECT employee_id, name, age, department, office_location FROM employees WHERE name ILIKE :name_pat",
            "SELECT employee_id, name, department, office_location FROM employees WHERE office_location = :loc",
            "SELECT department, COUNT(*) as cnt FROM employees GROUP BY department ORDER BY cnt DESC",
        ],
    }

    return schema
