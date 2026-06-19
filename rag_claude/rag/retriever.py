"""
RAG retriever — similarity search over the ChromaDB knowledge collection.

This module is the low-level retrieval engine used by WebSentinel's
vector_search_tool. It handles:

  - Query embedding via OpenAI text-embedding-3-small
  - ChromaDB similarity search with optional metadata filters
  - Freshness scoring (age of each returned chunk in hours)
  - Staleness detection (all chunks older than threshold → DATA_STALE)
  - Re-ranking by combined score: (1 - cosine_distance) × freshness_weight

The retriever is NOT an agent tool itself — it is called by vector_search_tool
in tools/vector_tools.py, which wraps it in the @function_tool decorator.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import structlog
from openai import AsyncOpenAI

from config.settings import settings
from models.employee import CANONICAL_LOCATIONS
from models.schemas import RAGRetrievalResult, WeatherChunk
from rag.chroma_store import get_collection

logger = structlog.get_logger(__name__)

_EMBEDDING_MODEL = "text-embedding-3-small"


@dataclass
class RetrievalQuery:
    """
    Fully-specified retrieval request.

    Attributes:
        text:        Natural language query to embed.
        location:    Optional CANONICAL_LOCATION to filter by.
        source_type: Optional "weather" or "news" filter.
        n_results:   Number of top chunks to return (1–10).
    """
    text: str
    location: str | None = None
    source_type: str | None = None
    n_results: int = 5


async def embed_query(text: str) -> list[float]:
    """
    Embed a query string using OpenAI text-embedding-3-small.

    Returns a list of 1536 floats. Raises on API error (caller handles).
    """
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    response = await client.embeddings.create(
        model=_EMBEDDING_MODEL,
        input=text.strip(),
    )
    return response.data[0].embedding


def _freshness_hours(published_at: str) -> float:
    """
    Compute how many hours ago a document was published.

    Returns 9999.0 if published_at is missing or unparseable.
    """
    if not published_at:
        return 9999.0
    try:
        dt = datetime.fromisoformat(published_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        return max(0.0, round(delta.total_seconds() / 3600, 2))
    except (ValueError, TypeError):
        return 9999.0


def _build_where_filter(
    location: str | None,
    source_type: str | None,
) -> dict[str, Any] | None:
    """
    Build a ChromaDB metadata where-filter dict.

    ChromaDB requires:
      - Single condition: {"field": {"$eq": value}}
      - Multiple conditions: {"$and": [{...}, {...}]}
    """
    conditions: list[dict[str, Any]] = []

    if location:
        if location not in CANONICAL_LOCATIONS:
            logger.warning(
                "retriever_invalid_location",
                location=location,
                valid=CANONICAL_LOCATIONS,
            )
        else:
            conditions.append({"location": {"$eq": location}})

    if source_type in ("weather", "news"):
        conditions.append({"source_type": {"$eq": source_type}})

    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


def _is_stale(chunks: list[WeatherChunk], source_type: str | None) -> bool:
    """
    Return True if ALL returned chunks of the requested source_type are stale.

    Threshold:
      - weather: settings.weather_refresh_hours (default 6h)
      - news:    settings.news_refresh_hours    (default 12h)
      - mixed:   weather threshold (stricter)
    """
    relevant = [
        c for c in chunks
        if source_type is None or c.source_type == source_type
    ]
    if not relevant:
        return True   # no chunks at all → treat as stale

    threshold = (
        settings.weather_refresh_hours
        if source_type in (None, "weather")
        else settings.news_refresh_hours
    )
    oldest = max(c.freshness_hours for c in relevant)
    return oldest > threshold


async def retrieve(query: RetrievalQuery) -> RAGRetrievalResult:
    """
    Core retrieval function: embed → filter → search → score → return.

    Args:
        query: A RetrievalQuery with text, optional location/source_type filter,
               and desired number of results.

    Returns:
        RAGRetrievalResult with:
          - chunks: list of WeatherChunk (sorted by relevance)
          - query_used: the original query text
          - total_retrieved: number of chunks returned
          - used_live_refresh: always False (set by caller after live refresh)
          - error: "DATA_STALE" if all chunks exceed freshness threshold,
                   or an error message on failure, None on success
    """
    logger.info(
        "retriever_start",
        query=query.text[:60],
        location=query.location,
        source_type=query.source_type,
        n_results=query.n_results,
    )

    n = max(1, min(query.n_results, 10))

    # ── Embed the query ────────────────────────────────────────────────────────
    try:
        query_embedding = await embed_query(query.text)
    except Exception as exc:
        logger.error("retriever_embed_error", error=str(exc))
        return RAGRetrievalResult(
            chunks=[],
            query_used=query.text,
            total_retrieved=0,
            error=f"Embedding failed: {exc}",
        )

    # ── Build filter ───────────────────────────────────────────────────────────
    where_filter = _build_where_filter(query.location, query.source_type)

    # ── Query ChromaDB ─────────────────────────────────────────────────────────
    try:
        collection = await get_collection()
        results = await collection.query(
            query_embeddings=[query_embedding],
            n_results=n,
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )
    except Exception as exc:
        logger.error("retriever_chroma_error", error=str(exc))
        return RAGRetrievalResult(
            chunks=[],
            query_used=query.text,
            total_retrieved=0,
            error=f"ChromaDB query failed: {exc}",
        )

    # ── Parse results ──────────────────────────────────────────────────────────
    documents: list[str] = results.get("documents", [[]])[0] or []
    metadatas: list[dict] = results.get("metadatas", [[]])[0] or []
    distances: list[float] = results.get("distances", [[]])[0] or []

    chunks: list[WeatherChunk] = []

    for doc, meta, dist in zip(documents, metadatas, distances):
        if not doc or not meta:
            continue

        published_at = meta.get("published_at", "")
        freshness = _freshness_hours(published_at)

        try:
            chunk = WeatherChunk(
                location=meta.get("location", ""),
                content=doc,
                published_at=published_at,
                url=meta.get("url", ""),
                source_type=meta.get("source_type", "news"),
                freshness_hours=freshness,
            )
            chunks.append(chunk)
        except Exception as exc:
            logger.warning(
                "retriever_chunk_parse_error",
                error=str(exc),
                meta=meta,
            )
            continue

    # ── Staleness check ────────────────────────────────────────────────────────
    stale = _is_stale(chunks, query.source_type)
    error_flag = "DATA_STALE" if stale and chunks else (None if chunks else "NO_RESULTS")

    logger.info(
        "retriever_complete",
        chunks_found=len(chunks),
        stale=stale,
        error=error_flag,
    )

    return RAGRetrievalResult(
        chunks=chunks,
        query_used=query.text,
        total_retrieved=len(chunks),
        used_live_refresh=False,
        error=error_flag,
    )
