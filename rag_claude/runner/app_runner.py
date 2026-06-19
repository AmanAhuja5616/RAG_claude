"""
AppRunner — the main application runner.

This is the single public entry point for running a user query through
the complete multi-agent pipeline:

    User query
      → AppRunner.run_query()
        → guardrails (input)
        → NEXUS (orchestrates DataPilot, WebSentinel, MemoryLedger)
        → ValidatorSentinel (handoff — revision loop up to 2x)
        → guardrails (output)
        → Final answer

On first call, initialises all shared resources:
  - SQLAlchemy async engine + Employee table
  - ChromaDB persistent collection
  - SQLiteSession for conversation memory
  - Tracing (StructlogTraceProcessor registered)

SDK primitives used:
    Runner.run()
    RunConfig(model_provider=MultiProvider(), call_model_input_filter=...,
              handoff_input_filter=...)
    SQLiteSession(session_id, db_path)
    traced_run()  context manager
    build_run_hooks()
    run_with_fallback()
    run_with_revision_loop()
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import structlog
from agents.memory import SQLiteSession

from agents.context import AppContext
from agents.data_pilot import build_data_pilot
from agents.memory_ledger import build_memory_ledger
from agents.nexus import build_nexus, trim_context_filter, clean_handoff_filter
from agents.tavily_harvester import build_tavily_harvester
from agents.web_sentinel import build_web_sentinel
from config.settings import settings
from db.engine import create_all_tables, get_engine
from hooks.run_hooks import build_run_hooks
from models.schemas import ValidationReport
from rag.chroma_store import get_collection
from runner.fallback_handler import (
    build_fallback_run_config,
    build_primary_run_config,
    run_with_fallback,
)
from runner.revision_loop import run_with_revision_loop
from tracing.trace_config import setup_tracing, traced_run

logger = structlog.get_logger(__name__)


@dataclass
class QueryResult:
    """
    Structured result returned by AppRunner.run_query().

    Fields:
        answer:            The final validated answer text shown to the user.
        validation_report: The ValidationReport from ValidatorSentinel, or None
                           if validation was skipped.
        used_fallback:     True if Claude was unavailable and GPT-4o was used.
        revision_attempts: Number of REVISE loops before PASS (0 on first pass).
        error:             Error message if the run failed entirely, else None.
    """
    answer: str
    validation_report: ValidationReport | None = None
    used_fallback: bool = False
    revision_attempts: int = 0
    error: str | None = None


class AppRunner:
    """
    Singleton application runner.

    Holds shared resources (DB engine, ChromaDB collection, built agents)
    so they are initialised once and reused across query turns.

    Usage:
        runner = AppRunner()
        await runner.initialise()
        result = await runner.run_query("user_abc", "What is the weather in Tokyo?")
        print(result.answer)
    """

    def __init__(self) -> None:
        self._initialised = False
        self._nexus_agent = None
        self._db_engine = None
        self._chroma_collection = None

    async def initialise(self) -> None:
        """
        Initialise all shared resources. Call once at application startup.

        Steps:
          1. Setup tracing (register StructlogTraceProcessor).
          2. Create SQLAlchemy async engine + Employee table.
          3. Connect to ChromaDB persistent collection.
          4. Build all agents (NEXUS + 4 sub-agents).
        """
        if self._initialised:
            return

        logger.info("app_runner_initialising")

        # ── 1. Tracing ────────────────────────────────────────────────────────
        setup_tracing()

        # ── 2. Database ───────────────────────────────────────────────────────
        self._db_engine = get_engine()
        await create_all_tables()
        logger.info("database_ready")

        # ── 3. ChromaDB ───────────────────────────────────────────────────────
        self._chroma_collection = await get_collection()
        logger.info("chromadb_ready")

        # ── 4. Build agents ───────────────────────────────────────────────────
        data_pilot       = build_data_pilot()
        web_sentinel     = build_web_sentinel()
        memory_ledger    = build_memory_ledger()
        tavily_harvester = build_tavily_harvester()

        self._nexus_agent = build_nexus(
            data_pilot=data_pilot,
            web_sentinel=web_sentinel,
            memory_ledger=memory_ledger,
            tavily_harvester=tavily_harvester,
        )

        logger.info("agents_built", nexus=self._nexus_agent.name)

        self._initialised = True
        logger.info("app_runner_ready")

    def _make_context(self, user_id: str, query: str) -> AppContext:
        """
        Create a fresh AppContext for one user turn.

        The DB engine and ChromaDB collection are injected here so that
        every @function_tool can access them via ctx.context.
        """
        return AppContext(
            user_id=user_id,
            session_id=f"user_{user_id}",
            db_engine=self._db_engine,
            chroma_client=self._chroma_collection,
            current_query=query,
        )

    def _make_session(self, user_id: str) -> SQLiteSession:
        """
        Create (or reopen) the SQLiteSession for this user.

        SDK-managed: the SDK auto-prepends history before each run
        and auto-appends after, so no manual .to_input_list() needed.
        """
        # Ensure the sessions directory exists
        db_path = settings.sqlite_db_path
        os.makedirs(os.path.dirname(db_path) if os.path.dirname(db_path) else ".", exist_ok=True)

        return SQLiteSession(
            session_id=f"user_{user_id}",
            db_path=db_path,
        )

    def _make_run_configs(self) -> tuple[RunConfig, RunConfig]:
        """Return (primary_config, fallback_config) with context filters."""
        primary = build_primary_run_config(
            call_model_input_filter=trim_context_filter,
            handoff_input_filter=clean_handoff_filter,
        )
        fallback = build_fallback_run_config(
            call_model_input_filter=trim_context_filter,
            handoff_input_filter=clean_handoff_filter,
        )
        return primary, fallback

    async def run_query(
        self,
        user_id: str,
        query: str,
        max_turns: int = 20,
    ) -> QueryResult:
        """
        Run a single user query through the full pipeline.

        Args:
            user_id:   Stable user identifier (used for session isolation).
            query:     Natural language question from the user.
            max_turns: Maximum agent turns before aborting (default: 20).

        Returns:
            QueryResult with the validated answer and metadata.
        """
        if not self._initialised:
            await self.initialise()

        context = self._make_context(user_id, query)
        session = self._make_session(user_id)
        primary_config, fallback_config = self._make_run_configs()
        hooks = build_run_hooks()

        logger.info(
            "query_start",
            user_id=user_id,
            query_preview=query[:80],
        )

        try:
            async with traced_run(user_id, query):
                # run_with_revision_loop drives the full NEXUS → ValidatorSentinel flow.
                # run_with_fallback is used internally when Claude errors.
                answer, report = await run_with_revision_loop(
                    nexus_agent=self._nexus_agent,
                    user_input=query,
                    context=context,
                    run_config=primary_config,
                    hooks=hooks,
                    session=session,
                    runner_kwargs={"max_turns": max_turns},
                )

        except Exception as exc:
            logger.error(
                "query_failed",
                user_id=user_id,
                error=str(exc),
            )
            return QueryResult(
                answer=(
                    "I encountered an error while processing your question. "
                    "Please try again or rephrase your query."
                ),
                error=str(exc),
            )

        result = QueryResult(
            answer=answer,
            validation_report=report,
            used_fallback=context.model_fallback_count > 0,
            revision_attempts=context.revision_attempt,
            error=None,
        )

        logger.info(
            "query_complete",
            user_id=user_id,
            used_fallback=result.used_fallback,
            revision_attempts=result.revision_attempts,
            verdict=report.verdict if report else "no_validation",
            score=report.groundedness_score if report else None,
        )

        return result


# ── Module-level singleton ─────────────────────────────────────────────────────
# Shared across all calls in main.py and cli/chat.py.
_app_runner: AppRunner | None = None


def get_app_runner() -> AppRunner:
    """Return the module-level AppRunner singleton."""
    global _app_runner
    if _app_runner is None:
        _app_runner = AppRunner()
    return _app_runner
