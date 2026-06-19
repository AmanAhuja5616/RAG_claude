"""
AppContext — the single dependency-injection object threaded through every
agent, tool, hook, and guardrail in the system via RunContextWrapper[AppContext].

All agents in a single Runner.run() call MUST share the same context type.
This dataclass is that shared type.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from chromadb import AsyncClient as ChromaAsyncClient
    from chromadb.api.models.AsyncCollection import AsyncCollection
    from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass
class AppContext:
    """
    Dependency-injection context passed to every tool, hook, and guardrail.

    Lifecycle:
        Created once per user turn in runner/app_runner.py.
        Passed to Runner.run(context=app_context).
        Accessible inside every @function_tool via ctx.context.

    Fields:
        user_id:                  Stable identifier for the current user.
        session_id:               SQLiteSession key (f"user_{user_id}").
        db_engine:                Shared async SQLAlchemy engine (singleton).
        chroma_client:            Shared ChromaDB async client (singleton).
        chroma_collection_name:   Name of the ChromaDB collection to query.
        model_fallback_count:     Incremented each time Claude -> GPT-4o fallback fires.
        current_query:            The raw NLP query from the user for this turn.
        current_query_metadata:   Arbitrary per-turn metadata (agent-set, tool-read).
        revision_attempt:         Which revision loop iteration we are on (0-based).
    """

    user_id: str
    session_id: str

    # Database handles — injected by app_runner.py at startup
    db_engine: Any = field(default=None)                    # AsyncEngine
    chroma_client: Any = field(default=None)                # ChromaDB AsyncClient
    chroma_collection_name: str = "rag_knowledge"

    # Run-time telemetry
    model_fallback_count: int = 0
    current_query: str = ""
    current_query_metadata: dict[str, Any] = field(default_factory=dict)
    revision_attempt: int = 0

    # ── Convenience helpers ────────────────────────────────────────────────────

    def mark_fallback(self) -> None:
        """Record that the primary model (Claude) failed and we fell back."""
        self.model_fallback_count += 1

    def next_revision(self) -> None:
        """Advance the revision attempt counter."""
        self.revision_attempt += 1

    def reset_revision(self) -> None:
        """Reset revision counter for a new query."""
        self.revision_attempt = 0
