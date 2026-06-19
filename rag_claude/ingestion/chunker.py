"""
Text chunker for the ingestion pipeline.

Splits raw Tavily content into overlapping fixed-size chunks before embedding.
Used by embed_and_store_tool (tools/vector_tools.py) and harvester_runner.py.

Design decisions:
  - Chunk size: 500 characters (not tokens). Character-based chunking avoids
    a tiktoken dependency and is sufficient for short news/weather snippets.
  - Overlap: 50 characters. Ensures sentences that span chunk boundaries
    are captured in at least one chunk.
  - Sentence-boundary preference: when possible, breaks at ". ", "? ", "! "
    rather than mid-word. Falls back to hard split if no boundary found
    within the last 20% of the chunk.
  - Minimum chunk length: 50 characters. Discards noise fragments.
  - Deduplication: identical chunks from the same document are dropped.
"""
from __future__ import annotations

import re

CHUNK_SIZE = 500       # characters
OVERLAP = 50           # characters
MIN_CHUNK_LEN = 50     # discard shorter fragments
BOUNDARY_SEARCH = 100  # look this many chars back for a sentence boundary


def _find_boundary(text: str, end: int) -> int:
    """
    Given a desired split position `end`, search backwards for the nearest
    sentence boundary ('.', '?', '!') followed by a space.
    Returns the adjusted split position, or the original `end` if not found.
    """
    search_start = max(0, end - BOUNDARY_SEARCH)
    segment = text[search_start:end]

    # Search from right to left for sentence-ending punctuation
    for i in range(len(segment) - 1, -1, -1):
        if segment[i] in ".?!" and i + 1 < len(segment) and segment[i + 1] == " ":
            return search_start + i + 2   # position after the space

    return end   # no boundary found, use hard split


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = OVERLAP,
    min_length: int = MIN_CHUNK_LEN,
) -> list[str]:
    """
    Split `text` into overlapping chunks.

    Args:
        text:       Raw input text to chunk.
        chunk_size: Target character length per chunk (default: 500).
        overlap:    Overlap between consecutive chunks (default: 50).
        min_length: Minimum characters for a chunk to be retained (default: 50).

    Returns:
        List of non-empty, deduplicated text chunks.

    Example:
        >>> chunks = chunk_text("Long article text...", chunk_size=500, overlap=50)
        >>> len(chunks)
        3
    """
    # Normalise whitespace
    text = re.sub(r"\s+", " ", text.strip())

    if not text:
        return []

    if len(text) <= chunk_size:
        return [text] if len(text) >= min_length else []

    chunks: list[str] = []
    seen: set[str] = set()
    start = 0

    while start < len(text):
        end = min(start + chunk_size, len(text))

        # Prefer sentence boundary if not at end of text
        if end < len(text):
            end = _find_boundary(text, end)

        chunk = text[start:end].strip()

        if len(chunk) >= min_length and chunk not in seen:
            chunks.append(chunk)
            seen.add(chunk)

        # Advance start, stepping back by overlap
        start = end - overlap
        if start <= 0 or start >= len(text):
            break

    return chunks


def chunk_document(
    content: str,
    headline: str = "",
    prepend_headline: bool = True,
) -> list[str]:
    """
    Chunk a full document, optionally prepending the headline to each chunk.

    Prepending the headline helps the embedding model associate every chunk
    with the article's topic, improving retrieval relevance.

    Args:
        content:          The full document text.
        headline:         Article headline or title.
        prepend_headline: If True, prefix each chunk with "Headline: {headline}. ".

    Returns:
        List of chunks, each optionally prefixed with the headline.
    """
    raw_chunks = chunk_text(content)

    if not prepend_headline or not headline:
        return raw_chunks

    prefix = f"Headline: {headline.strip()}. "
    result: list[str] = []
    for chunk in raw_chunks:
        prefixed = prefix + chunk
        # Truncate to CHUNK_SIZE + len(prefix) max to stay within embedding limits
        result.append(prefixed[:CHUNK_SIZE + len(prefix)])

    return result
