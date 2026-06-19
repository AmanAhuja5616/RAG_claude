"""
ChromaDB client factory and collection management.

Provides:
  - get_chroma_client()     — singleton async ChromaDB client
  - get_collection()        — get or create the "rag_knowledge" collection
  - collection_stats()      — count documents, breakdown by source_type/location

ChromaDB collection schema (matches vector_tools.py):
    id:              sha256(url + canonical_location)[:32]  — deterministic
    document:        chunked text (≤550 chars)
    embedding:       float[1536]  (text-embedding-3-small)
    metadata:
        source_type:    "news" | "weather"
        location:       one of CANONICAL_LOCATIONS
        headline:       str (≤200 chars)
        published_at:   ISO 8601 UTC
        url:            str
        freshness_hours: float (0.0 at insert; recomputed at query time)

Persistence:
    ChromaDB stores its SQLite database at settings.chroma_persist_path.
    The directory is created automatically on first use.
    Re-initialising the client on an existing directory is safe — all data
    is preserved.
"""
from __future__ import annotations

import os
from typing import Any

import chromadb
import structlog
from chromadb import AsyncClientAPI, Collection
from chromadb.config import Settings as ChromaSettings

from config.settings import settings

logger = structlog.get_logger(__name__)

_COLLECTION_NAME = "rag_knowledge"
_client: AsyncClientAPI | None = None
_collection: Any | None = None   # chromadb.AsyncCollection


async def get_chroma_client() -> AsyncClientAPI:
    """
    Return the singleton async ChromaDB client.

    Creates a persistent client on first call.
    The persist directory is created automatically if it doesn't exist.

    Returns:
        chromadb.AsyncClientAPI connected to the local persistent store.
    """
    global _client

    if _client is not None:
        return _client

    persist_path = settings.chroma_persist_path
    os.makedirs(persist_path, exist_ok=True)

    _client = await chromadb.AsyncClient(
        settings=ChromaSettings(
            chroma_db_impl="duckdb+parquet",
            persist_directory=persist_path,
            anonymized_telemetry=False,
        )
    )

    logger.info(
        "chroma_client_created",
        persist_path=persist_path,
    )

    return _client


async def get_collection(
    collection_name: str = _COLLECTION_NAME,
) -> Any:
    """
    Get or create the ChromaDB collection.

    Uses cosine distance for similarity search — appropriate for
    normalised text embeddings from text-embedding-3-small.

    get_or_create_collection is idempotent:
    - If the collection exists, returns it unchanged.
    - If not, creates it with the correct distance metric.

    Args:
        collection_name: Name of the ChromaDB collection (default: "rag_knowledge").

    Returns:
        chromadb.AsyncCollection ready for query/upsert operations.
    """
    global _collection

    if _collection is not None:
        return _collection

    client = await get_chroma_client()

    _collection = await client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},   # cosine similarity for text embeddings
    )

    count = await _collection.count()
    logger.info(
        "chroma_collection_ready",
        collection=collection_name,
        existing_docs=count,
    )

    return _collection


async def collection_stats() -> dict[str, Any]:
    """
    Return statistics about the current state of the knowledge collection.

    Queries ChromaDB for total count and breakdown by source_type and location.
    Used by ingest_now.py and the CLI to show ingestion status.

    Returns:
        {
          "total_documents": int,
          "by_source_type": {"weather": int, "news": int},
          "by_location": {"Mumbai, India": int, ...},
          "collection_name": str,
        }
    """
    collection = await get_collection()

    total = await collection.count()

    if total == 0:
        return {
            "total_documents": 0,
            "by_source_type": {"weather": 0, "news": 0},
            "by_location": {},
            "collection_name": _COLLECTION_NAME,
        }

    # Fetch all metadata (no embeddings needed for stats)
    all_results = await collection.get(include=["metadatas"])
    metadatas = all_results.get("metadatas", []) or []

    by_source: dict[str, int] = {"weather": 0, "news": 0}
    by_location: dict[str, int] = {}

    for meta in metadatas:
        if not meta:
            continue
        src = meta.get("source_type", "unknown")
        loc = meta.get("location", "unknown")
        by_source[src] = by_source.get(src, 0) + 1
        by_location[loc] = by_location.get(loc, 0) + 1

    return {
        "total_documents": total,
        "by_source_type": by_source,
        "by_location": by_location,
        "collection_name": _COLLECTION_NAME,
    }


async def reset_collection() -> None:
    """
    Delete and recreate the collection. USE WITH CARE — destroys all data.

    Only called from ingest_now.py with the --reset flag for development resets.
    Not called during normal operation.
    """
    global _collection

    client = await get_chroma_client()

    try:
        await client.delete_collection(_COLLECTION_NAME)
        logger.warning("chroma_collection_deleted", collection=_COLLECTION_NAME)
    except Exception:
        pass  # collection may not exist yet

    _collection = None
    await get_collection()   # recreate
    logger.info("chroma_collection_reset", collection=_COLLECTION_NAME)
