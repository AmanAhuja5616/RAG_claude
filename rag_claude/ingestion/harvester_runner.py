"""
TavilyHarvester runner — orchestrates the ingestion pipeline.

Two entry points:
  1. run_startup_ingestion(context)
     Called once at app startup (main.py) to pre-populate ChromaDB with
     weather for all 15 canonical cities and 10 news articles.

  2. run_location_refresh(context, location)
     Called on-demand when WebSentinel's vector_search_tool returns
     DATA_STALE for a specific location. Refreshes only that location.

Both functions work at the Python level (no agent Runner.run() call needed)
because the ingestion logic is fully deterministic — no LLM reasoning required.
The TavilyHarvester Agent is used for on-demand refresh triggered BY NEXUS
(where the Agent SDK as_tool() pattern is appropriate).

Idempotency guarantee:
  All upsert IDs are deterministic = sha256(url + location)[:32].
  Re-running this function is always safe — no duplicates are created.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import structlog
from openai import AsyncOpenAI
from tavily import AsyncTavilyClient
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from config.settings import settings
from ingestion.chunker import chunk_document
from models.employee import CANONICAL_LOCATIONS
from rag.chroma_store import get_collection, collection_stats

logger = structlog.get_logger(__name__)

# ── Embedding helper ──────────────────────────────────────────────────────────

async def _embed(text: str) -> list[float]:
    """Embed a single text chunk via OpenAI text-embedding-3-small."""
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    resp = await client.embeddings.create(
        model="text-embedding-3-small",
        input=text,
    )
    return resp.data[0].embedding


# ── Tavily search helper ──────────────────────────────────────────────────────

_retry = retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)


@_retry
async def _search_tavily(query: str, topic: str, max_results: int) -> list[dict[str, Any]]:
    """Call Tavily with retry/backoff. Returns list of result dicts."""
    client = AsyncTavilyClient(api_key=settings.tavily_api_key)
    resp = await client.search(
        query=query,
        max_results=max_results,
        topic=topic,
        include_answer=False,
        include_raw_content=False,
    )
    return resp.get("results", [])


# ── Document ID helper (matches vector_tools.py) ──────────────────────────────

import hashlib

def _doc_id(url: str, location: str) -> str:
    return hashlib.sha256(f"{url}||{location}".encode()).hexdigest()[:32]


# ── Single document ingestion ─────────────────────────────────────────────────

async def _ingest_result(
    result: dict[str, Any],
    location: str,
    source_type: str,
    collection: Any,
) -> int:
    """
    Chunk, embed, and upsert a single Tavily result into ChromaDB.

    Args:
        result:      A single Tavily search result dict.
        location:    CANONICAL_LOCATION string for this document.
        source_type: "weather" or "news".
        collection:  The ChromaDB async collection.

    Returns:
        Number of chunks successfully stored (0 on failure).
    """
    url = result.get("url", "")
    content = result.get("content", "")
    headline = result.get("title", "")
    published_at = result.get("published_date") or datetime.now(timezone.utc).isoformat()

    if not content or not url:
        return 0

    chunks = chunk_document(content, headline=headline, prepend_headline=True)
    if not chunks:
        return 0

    stored = 0
    base_id = _doc_id(url, location)

    for i, chunk_text in enumerate(chunks):
        doc_id = f"{base_id}_{i}" if len(chunks) > 1 else base_id
        try:
            embedding = await _embed(chunk_text)
        except Exception as exc:
            logger.warning("ingestion_embed_error", url=url, chunk=i, error=str(exc))
            continue

        metadata = {
            "source_type": source_type,
            "location": location,
            "headline": headline[:200],
            "published_at": published_at,
            "url": url,
            "freshness_hours": 0.0,
        }

        try:
            await collection.upsert(
                ids=[doc_id],
                embeddings=[embedding],
                documents=[chunk_text],
                metadatas=[metadata],
            )
            stored += 1
        except Exception as exc:
            logger.warning("ingestion_upsert_error", doc_id=doc_id, error=str(exc))
            continue

    return stored


# ── Weather ingestion for one location ────────────────────────────────────────

async def ingest_weather_for_location(
    location: str,
    collection: Any,
    max_results: int = 3,
) -> dict[str, Any]:
    """
    Fetch and store weather data for a single canonical location.

    Args:
        location:    One of CANONICAL_LOCATIONS.
        collection:  ChromaDB async collection.
        max_results: Number of Tavily results to fetch (default: 3).

    Returns:
        {"location": str, "chunks_stored": int, "error": str | None}
    """
    if location not in CANONICAL_LOCATIONS:
        return {"location": location, "chunks_stored": 0, "error": "Invalid location"}

    query = f"current weather forecast {location}"
    logger.info("ingesting_weather", location=location)

    try:
        results = await _search_tavily(query, topic="general", max_results=max_results)
    except Exception as exc:
        logger.error("ingestion_tavily_weather_error", location=location, error=str(exc))
        return {"location": location, "chunks_stored": 0, "error": str(exc)}

    total_stored = 0
    for r in results:
        stored = await _ingest_result(r, location, "weather", collection)
        total_stored += stored

    logger.info("weather_ingested", location=location, chunks=total_stored)
    return {"location": location, "chunks_stored": total_stored, "error": None}


# ── News ingestion (global, not location-specific) ────────────────────────────

async def ingest_news(
    collection: Any,
    max_results: int = 10,
) -> dict[str, Any]:
    """
    Fetch and store the latest news articles across topics.

    News is not location-filtered during ingestion. Articles that mention
    specific cities will have their location set to "New York, USA" by default
    (a neutral fallback — news retrieval is primarily by semantic similarity
    rather than exact location matching).

    Returns:
        {"chunks_stored": int, "articles_fetched": int, "error": str | None}
    """
    query = "latest world news technology business finance"
    logger.info("ingesting_news", max_results=max_results)

    try:
        results = await _search_tavily(query, topic="news", max_results=max_results)
    except Exception as exc:
        logger.error("ingestion_tavily_news_error", error=str(exc))
        return {"chunks_stored": 0, "articles_fetched": 0, "error": str(exc)}

    total_stored = 0
    for r in results:
        # Default location for general news — retrieval is semantic, not geo-filtered
        stored = await _ingest_result(r, "New York, USA", "news", collection)
        total_stored += stored

    logger.info("news_ingested", articles=len(results), chunks=total_stored)
    return {
        "chunks_stored": total_stored,
        "articles_fetched": len(results),
        "error": None,
    }


# ── Full startup ingestion ─────────────────────────────────────────────────────

async def run_startup_ingestion(
    weather_results_per_city: int = 3,
    news_results: int = 10,
    concurrency: int = 3,
) -> dict[str, Any]:
    """
    Pre-populate ChromaDB with weather for all 15 cities + news articles.

    Runs at application startup (called from main.py).
    Uses asyncio.Semaphore to limit concurrent Tavily calls and avoid
    rate-limit errors.

    Args:
        weather_results_per_city: Tavily results per city (default: 3).
        news_results:             Total news articles to fetch (default: 10).
        concurrency:              Max simultaneous Tavily API calls (default: 3).

    Returns:
        Summary dict with per-location results and total chunks stored.
    """
    logger.info("startup_ingestion_begin", locations=len(CANONICAL_LOCATIONS))

    collection = await get_collection()
    semaphore = asyncio.Semaphore(concurrency)

    async def limited_weather(loc: str) -> dict[str, Any]:
        async with semaphore:
            return await ingest_weather_for_location(
                loc, collection, weather_results_per_city
            )

    # Fetch all 15 cities concurrently (rate-limited)
    weather_tasks = [limited_weather(loc) for loc in CANONICAL_LOCATIONS]
    weather_results = await asyncio.gather(*weather_tasks, return_exceptions=False)

    # News is one batch call — no concurrency needed
    news_result = await ingest_news(collection, news_results)

    total_chunks = sum(r["chunks_stored"] for r in weather_results) + news_result["chunks_stored"]

    summary = {
        "total_chunks_stored": total_chunks,
        "weather_by_location": {r["location"]: r["chunks_stored"] for r in weather_results},
        "news_chunks_stored": news_result["chunks_stored"],
        "news_articles_fetched": news_result["articles_fetched"],
        "news_error": news_result["error"],
        "weather_errors": [r for r in weather_results if r["error"]],
    }

    logger.info(
        "startup_ingestion_complete",
        total_chunks=total_chunks,
        weather_errors=len(summary["weather_errors"]),
    )

    return summary


# ── On-demand refresh for a single location ────────────────────────────────────

async def run_location_refresh(location: str) -> dict[str, Any]:
    """
    Refresh weather data for a single canonical location.

    Called by the TavilyHarvester agent (via as_tool) when NEXUS detects
    stale data. Also callable directly from the CLI.

    Args:
        location: A CANONICAL_LOCATION string.

    Returns:
        {"refreshed": bool, "location": str, "chunks_stored": int, "error": str | None}
    """
    if location not in CANONICAL_LOCATIONS:
        return {
            "refreshed": False,
            "location": location,
            "chunks_stored": 0,
            "error": f"'{location}' is not a canonical location.",
        }

    logger.info("location_refresh_begin", location=location)
    collection = await get_collection()
    result = await ingest_weather_for_location(location, collection, max_results=3)

    return {
        "refreshed": result["error"] is None,
        "location": result["location"],
        "chunks_stored": result["chunks_stored"],
        "error": result["error"],
    }
