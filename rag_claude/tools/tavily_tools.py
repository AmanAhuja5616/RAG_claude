"""
Tavily tools for TavilyHarvester and WebSentinel agents.

Wraps the Tavily Python SDK (AsyncTavilyClient) with:
  - Structured output via Pydantic
  - Location normalisation via location_mapper_tool
  - Process-level LRU cache for location mappings (avoids redundant LLM calls)
  - Retry/backoff via tenacity for Tavily rate limits

Tavily SDK reference: https://docs.tavily.com/sdk/python/reference
"""
from __future__ import annotations

import functools
from typing import Any

import structlog
from agents import RunContextWrapper, function_tool
from openai import AsyncOpenAI
from tavily import AsyncTavilyClient
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from agents.context import AppContext
from config.settings import settings
from models.employee import CANONICAL_LOCATIONS
from models.schemas import LocationMapResult

logger = structlog.get_logger(__name__)

# ── Process-level location mapping cache ──────────────────────────────────────
# Avoids repeated LLM calls for the same raw location string within a process.
_location_cache: dict[str, str] = {}

# ── Tavily retry policy ────────────────────────────────────────────────────────
_tavily_retry = retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)


@_tavily_retry
async def _tavily_search(
    query: str,
    max_results: int,
    topic: str = "general",
) -> list[dict[str, Any]]:
    """
    Internal helper: call Tavily search with retry/backoff.

    Args:
        query:       Search query string.
        max_results: Number of results to request (1-20).
        topic:       Tavily topic filter: "general", "news".

    Returns:
        List of result dicts from Tavily, each with keys:
        title, url, content, score, published_date (optional).
    """
    client = AsyncTavilyClient(api_key=settings.tavily_api_key)
    response = await client.search(
        query=query,
        max_results=max_results,
        topic=topic,
        include_answer=False,
        include_raw_content=False,
    )
    return response.get("results", [])


@function_tool(strict_mode=True)
async def tavily_search_tool(
    ctx: RunContextWrapper[AppContext],
    query: str,
    topic: str,
    location_hint: str | None,
    max_results: int,
) -> dict[str, Any]:
    """
    Search the web via Tavily and return structured results.

    Use this to fetch live news or weather for a specific location.
    Always pass a location_hint when fetching weather data so the results
    can be correctly tagged with a CANONICAL_LOCATION.

    Args:
        query:         The search query. For weather, include the city name,
                       e.g. "current weather Mumbai India".
                       For news, describe the topic, e.g. "tech news London UK".
        topic:         Tavily topic filter. Use "news" for news articles,
                       "general" for weather and other queries.
        location_hint: Raw location string to attach to results, e.g. "Mumbai".
                       Will be normalised to a canonical location by
                       location_mapper_tool. Pass null if not location-specific.
        max_results:   Number of results to fetch (1 to 10).

    Returns:
        {
          "results": [
            {
              "title": str,
              "url": str,
              "content": str,
              "score": float,
              "published_date": str | null,
              "location_hint": str | null
            },
            ...
          ],
          "total": int,
          "query": str,
          "error": str | null
        }
    """
    logger.info(
        "tavily_search_tool_called",
        user_id=ctx.context.user_id,
        query=query,
        topic=topic,
        location_hint=location_hint,
    )

    max_results = max(1, min(max_results or settings.tavily_max_results, 10))

    # Validate topic
    if topic not in ("general", "news"):
        topic = "general"

    try:
        raw_results = await _tavily_search(
            query=query,
            max_results=max_results,
            topic=topic,
        )
    except Exception as exc:
        logger.error("tavily_search_tool_error", error=str(exc), query=query)
        return {
            "results": [],
            "total": 0,
            "query": query,
            "error": f"Tavily search failed after retries: {exc}",
        }

    structured: list[dict[str, Any]] = []
    for r in raw_results:
        structured.append(
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "content": r.get("content", ""),
                "score": float(r.get("score", 0.0)),
                "published_date": r.get("published_date"),
                "location_hint": location_hint,
            }
        )

    logger.info(
        "tavily_search_tool_success",
        results_count=len(structured),
        query=query,
    )

    return {
        "results": structured,
        "total": len(structured),
        "query": query,
        "error": None,
    }


@function_tool(strict_mode=True)
async def location_mapper_tool(
    ctx: RunContextWrapper[AppContext],
    raw_location: str,
) -> dict[str, Any]:
    """
    Map a raw, free-form location string to one of the 15 canonical locations.

    Uses an LLM call (gpt-4o-mini) to do semantic / fuzzy matching.
    Results are cached in memory for the lifetime of the process so repeated
    calls with the same input never hit the API again.

    Args:
        raw_location: Any location string, e.g. "NYC", "Greater London",
                      "Northern California", "Bombay", "Bengaluru".

    Returns:
        A dict matching LocationMapResult schema:
        {
          "canonical_location": str,   # one of CANONICAL_LOCATIONS
          "confidence": float,         # 0.0-1.0
          "matched_from": str          # the original raw_location
        }

    If no match is found with confidence >= 0.5, returns the closest match
    with a low confidence score. The caller should check confidence and
    decide whether to proceed or ask for clarification.
    """
    logger.info(
        "location_mapper_tool_called",
        user_id=ctx.context.user_id,
        raw_location=raw_location,
    )

    # ── Cache hit ──────────────────────────────────────────────────────────────
    cache_key = raw_location.strip().lower()
    if cache_key in _location_cache:
        cached = _location_cache[cache_key]
        logger.info("location_mapper_cache_hit", raw=raw_location, canonical=cached)
        return LocationMapResult(
            canonical_location=cached,
            confidence=1.0,
            matched_from=raw_location,
        ).model_dump()

    # ── Exact match (fast path) ────────────────────────────────────────────────
    raw_stripped = raw_location.strip()
    if raw_stripped in CANONICAL_LOCATIONS:
        _location_cache[cache_key] = raw_stripped
        return LocationMapResult(
            canonical_location=raw_stripped,
            confidence=1.0,
            matched_from=raw_location,
        ).model_dump()

    # ── LLM fuzzy match ────────────────────────────────────────────────────────
    locations_list = "\n".join(f"  - {loc}" for loc in CANONICAL_LOCATIONS)
    system_prompt = (
        "You are a location normaliser. Given a raw location string, "
        "you must identify which of the following 15 canonical locations "
        "it best matches. Return ONLY a JSON object with keys: "
        "'canonical_location' (string, must be one of the list), "
        "'confidence' (float 0.0-1.0). "
        "If no match is reasonable, return the closest with confidence < 0.5."
    )
    user_prompt = (
        f"Raw location: \"{raw_location}\"\n\n"
        f"Canonical location options:\n{locations_list}\n\n"
        "Return JSON only."
    )

    try:
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        response = await client.chat.completions.create(
            model=settings.lightweight_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.0,
            max_tokens=100,
        )
        import json
        parsed = json.loads(response.choices[0].message.content)
        canonical = parsed.get("canonical_location", "")
        confidence = float(parsed.get("confidence", 0.0))

        # Validate the LLM didn't hallucinate a location
        if canonical not in CANONICAL_LOCATIONS:
            logger.warning(
                "location_mapper_llm_invalid_canonical",
                returned=canonical,
                raw=raw_location,
            )
            # Fall back to closest string match
            canonical = _fuzzy_fallback(raw_location)
            confidence = 0.3

    except Exception as exc:
        logger.error("location_mapper_llm_error", error=str(exc), raw=raw_location)
        canonical = _fuzzy_fallback(raw_location)
        confidence = 0.2

    # ── Cache and return ───────────────────────────────────────────────────────
    _location_cache[cache_key] = canonical

    result = LocationMapResult(
        canonical_location=canonical,
        confidence=confidence,
        matched_from=raw_location,
    )

    logger.info(
        "location_mapper_tool_success",
        raw=raw_location,
        canonical=canonical,
        confidence=confidence,
    )

    return result.model_dump()


def _fuzzy_fallback(raw: str) -> str:
    """
    Simple substring fallback: return the canonical location whose name
    has the most characters in common with the raw string.
    Used only when the LLM call fails or returns an invalid location.
    """
    raw_lower = raw.lower()
    best = CANONICAL_LOCATIONS[0]
    best_score = 0
    for loc in CANONICAL_LOCATIONS:
        # Count matching tokens
        loc_tokens = set(loc.lower().replace(",", "").split())
        raw_tokens = set(raw_lower.replace(",", "").split())
        score = len(loc_tokens & raw_tokens)
        if score > best_score:
            best_score = score
            best = loc
    return best
