"""
Vector store tools for WebSentinel agent.

Handles:
  - Similarity search against the ChromaDB "rag_knowledge" collection.
  - Embedding + upserting new content (used by TavilyHarvester and on-demand
    refresh triggered by WebSentinel when data is stale).

ChromaDB collection schema reminder:
    id:              sha256(url + canonical_location)[:32]
    document:        chunked text
    embedding:       float[1536]  (text-embedding-3-small)
    metadata:
        source_type:    "news" | "weather"
        location:       one of CANONICAL_LOCATIONS
        headline:       str
        published_at:   ISO 8601
        url:            str
        freshness_hours: float   (computed at insert time, not updated)
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

import structlog
from agents import RunContextWrapper, function_tool
from openai import AsyncOpenAI

from agents.context import AppContext
from config.settings import settings
from models.employee import CANONICAL_LOCATIONS
from models.schemas import RAGRetrievalResult, WeatherChunk

logger = structlog.get_logger(__name__)

_EMBEDDING_MODEL = "text-embedding-3-small"
_DEFAULT_N_RESULTS = 5
_STALENESS_HOURS_WEATHER = settings.weather_refresh_hours
_STALENESS_HOURS_NEWS = settings.news_refresh_hours


def _make_doc_id(url: str, location: str) -> str:
    """
    Deterministic, collision-resistant document ID.

    Using the same URL + location always produces the same ID, making
    upsert idempotent — re-ingesting the same article never creates duplicates.
    """
    raw = f"{url}||{location}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _compute_freshness_hours(published_at_iso: str) -> float:
    """Return how many hours ago published_at_iso was, relative to now."""
    try:
        published = datetime.fromisoformat(published_at_iso)
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - published
        return round(delta.total_seconds() / 3600, 2)
    except Exception:
        return 9999.0  # treat unparseable dates as maximally stale


async def _embed_text(text: str) -> list[float]:
    """
    Embed a single text string using OpenAI text-embedding-3-small.

    Returns a list of 1536 floats.
    """
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    response = await client.embeddings.create(
        model=_EMBEDDING_MODEL,
        input=text,
    )
    return response.data[0].embedding


@function_tool(strict_mode=True)
async def vector_search_tool(
    ctx: RunContextWrapper[AppContext],
    query: str,
    location: str | None,
    source_type: str | None,
    n_results: int,
) -> dict[str, Any]:
    """
    Search the ChromaDB vector store for relevant news or weather chunks.

    Args:
        query:       Natural language query to embed and search with.
                     Example: "weather in Mumbai", "tech news London".
        location:    Optional CANONICAL_LOCATION string to filter results.
                     Must exactly match one of the 15 canonical locations
                     (e.g. "Mumbai, India", "London, UK"). Pass null to
                     search all locations.
        source_type: Optional filter: "weather" or "news". Pass null for both.
        n_results:   Number of top chunks to return (1-10). Default: 5.

    Returns:
        A dict matching RAGRetrievalResult schema with the top matching chunks,
        each containing location, content, published_at, url, source_type,
        and freshness_hours.
    """
    logger.info(
        "vector_search_tool_called",
        user_id=ctx.context.user_id,
        query=query,
        location=location,
        source_type=source_type,
        n_results=n_results,
    )

    # Clamp n_results to a safe range
    n_results = max(1, min(n_results or _DEFAULT_N_RESULTS, 10))

    collection = ctx.context.chroma_client
    if collection is None:
        logger.error("vector_search_tool_no_chroma_client")
        return RAGRetrievalResult(
            chunks=[],
            query_used=query,
            total_retrieved=0,
            error="ChromaDB client not initialised in context.",
        ).model_dump(mode="json")

    # ── Build where filter ─────────────────────────────────────────────────────
    where: dict[str, Any] | None = None
    conditions: list[dict] = []

    if location:
        if location not in CANONICAL_LOCATIONS:
            logger.warning(
                "vector_search_tool_invalid_location",
                location=location,
                valid=CANONICAL_LOCATIONS,
            )
        else:
            conditions.append({"location": {"$eq": location}})

    if source_type in ("weather", "news"):
        conditions.append({"source_type": {"$eq": source_type}})

    if len(conditions) == 1:
        where = conditions[0]
    elif len(conditions) > 1:
        where = {"$and": conditions}

    # ── Embed the query ────────────────────────────────────────────────────────
    try:
        query_embedding = await _embed_text(query)
    except Exception as exc:
        logger.error("vector_search_embed_error", error=str(exc))
        return RAGRetrievalResult(
            chunks=[],
            query_used=query,
            total_retrieved=0,
            error=f"Embedding error: {exc}",
        ).model_dump(mode="json")

    # ── Query ChromaDB ─────────────────────────────────────────────────────────
    try:
        chroma_collection = ctx.context.chroma_client
        results = await chroma_collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
    except Exception as exc:
        logger.error("vector_search_chroma_error", error=str(exc))
        return RAGRetrievalResult(
            chunks=[],
            query_used=query,
            total_retrieved=0,
            error=f"ChromaDB query error: {exc}",
        ).model_dump(mode="json")

    # ── Parse results ──────────────────────────────────────────────────────────
    chunks: list[WeatherChunk] = []
    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]

    for doc, meta in zip(documents, metadatas):
        if not doc or not meta:
            continue
        published_at = meta.get("published_at", "")
        freshness = _compute_freshness_hours(published_at) if published_at else 9999.0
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
            logger.warning("vector_search_chunk_parse_error", error=str(exc), meta=meta)
            continue

    # ── Staleness check ────────────────────────────────────────────────────────
    # Flag if ALL returned weather chunks are stale — the caller (WebSentinel)
    # will decide whether to trigger a live refresh.
    is_stale = False
    weather_chunks = [c for c in chunks if c.source_type == "weather"]
    if weather_chunks:
        oldest = max(c.freshness_hours for c in weather_chunks)
        threshold = _STALENESS_HOURS_WEATHER if source_type == "weather" else _STALENESS_HOURS_NEWS
        is_stale = oldest > threshold

    if is_stale:
        logger.info(
            "vector_search_stale_data",
            location=location,
            oldest_hours=oldest,
            threshold=threshold,
        )

    result_obj = RAGRetrievalResult(
        chunks=chunks,
        query_used=query,
        total_retrieved=len(chunks),
        used_live_refresh=False,  # set to True by embed_and_store_tool caller
        error="DATA_STALE" if is_stale else None,
    )

    logger.info(
        "vector_search_tool_success",
        chunks_returned=len(chunks),
        stale=is_stale,
    )

    return result_obj.model_dump(mode="json")


@function_tool(strict_mode=True)
async def embed_and_store_tool(
    ctx: RunContextWrapper[AppContext],
    content: str,
    location: str,
    source_type: str,
    headline: str,
    published_at: str,
    url: str,
) -> dict[str, Any]:
    """
    Chunk, embed, and upsert a single piece of content into ChromaDB.

    Called by TavilyHarvester after fetching from Tavily, and by WebSentinel
    during on-demand refresh.

    Args:
        content:      The raw text to embed and store (will be chunked if long).
        location:     CANONICAL_LOCATION string this content is about.
                      MUST be one of the 15 canonical locations.
        source_type:  "weather" or "news".
        headline:     Short title or headline for the content.
        published_at: ISO 8601 publication timestamp.
        url:          Source URL (used for deduplication).

    Returns:
        {"success": true, "doc_id": str, "chunks_stored": int}
        or {"success": false, "error": str}
    """
    logger.info(
        "embed_and_store_tool_called",
        location=location,
        source_type=source_type,
        url=url,
    )

    # ── Validate location ──────────────────────────────────────────────────────
    if location not in CANONICAL_LOCATIONS:
        error_msg = (
            f"Location '{location}' is not in CANONICAL_LOCATIONS. "
            f"Run location_mapper_tool first to normalise it."
        )
        logger.error("embed_and_store_invalid_location", location=location)
        return {"success": False, "error": error_msg}

    if source_type not in ("weather", "news"):
        return {"success": False, "error": f"source_type must be 'weather' or 'news', got '{source_type}'"}

    chroma_collection = ctx.context.chroma_client
    if chroma_collection is None:
        return {"success": False, "error": "ChromaDB client not initialised in context."}

    # ── Chunk the content ──────────────────────────────────────────────────────
    # Simple fixed-size chunker: 500 chars with 50 char overlap.
    # For Batch 5 the dedicated chunker.py will replace this inline logic.
    chunk_size = 500
    overlap = 50
    chunks: list[str] = []

    if len(content) <= chunk_size:
        chunks = [content.strip()]
    else:
        start = 0
        while start < len(content):
            end = min(start + chunk_size, len(content))
            chunk = content[start:end].strip()
            if chunk:
                chunks.append(chunk)
            start += chunk_size - overlap

    if not chunks:
        return {"success": False, "error": "Content produced no chunks after splitting."}

    # ── Embed and upsert each chunk ────────────────────────────────────────────
    stored_count = 0
    base_doc_id = _make_doc_id(url, location)

    for i, chunk_text in enumerate(chunks):
        doc_id = f"{base_doc_id}_{i}" if len(chunks) > 1 else base_doc_id
        try:
            embedding = await _embed_text(chunk_text)
        except Exception as exc:
            logger.error("embed_and_store_embed_error", error=str(exc), chunk_index=i)
            continue

        metadata = {
            "source_type": source_type,
            "location": location,
            "headline": headline[:200],   # cap headline length
            "published_at": published_at,
            "url": url,
            "freshness_hours": 0.0,       # brand new at insert time
        }

        try:
            await chroma_collection.upsert(
                ids=[doc_id],
                embeddings=[embedding],
                documents=[chunk_text],
                metadatas=[metadata],
            )
            stored_count += 1
        except Exception as exc:
            logger.error("embed_and_store_upsert_error", error=str(exc), doc_id=doc_id)
            continue

    if stored_count == 0:
        return {"success": False, "error": "Failed to store any chunks."}

    logger.info(
        "embed_and_store_tool_success",
        doc_id=base_doc_id,
        chunks_stored=stored_count,
        location=location,
        source_type=source_type,
    )

    return {
        "success": True,
        "doc_id": base_doc_id,
        "chunks_stored": stored_count,
        "location": location,
        "source_type": source_type,
    }
