"""
Pydantic v2 schemas for request/response validation.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class EmployeeRecord(BaseModel):
    """Single employee record from database."""

    model_config = ConfigDict(strict=True)

    employee_id: str
    name: str
    age: int
    department: str
    office_location: str
    email: str
    salary: int
    hire_date: datetime


class EmployeeQueryResult(BaseModel):
    """Result of an employee database query."""

    model_config = ConfigDict(strict=True)

    employees: list[EmployeeRecord]
    query_used: str
    total_found: int
    error: str | None = None


class WeatherChunk(BaseModel):
    """Single chunk of weather or news data."""

    model_config = ConfigDict(strict=True)

    location: str
    content: str
    published_at: str
    url: str
    source_type: Literal["news", "weather"]
    freshness_hours: float


class RAGRetrievalResult(BaseModel):
    """Result of RAG retrieval from vector store or live sources."""

    model_config = ConfigDict(strict=True)

    chunks: list[WeatherChunk]
    query_used: str
    total_retrieved: int
    used_live_refresh: bool = False
    error: str | None = None


class ValidationReport(BaseModel):
    """Output of a validation/grounding check on generated content."""

    model_config = ConfigDict(strict=True)

    groundedness_score: float
    hallucination_flags: list[str]
    source_citations: list[str]
    verdict: Literal["PASS", "REVISE", "REJECT"]
    revision_guidance: str | None = None


class LocationMapResult(BaseModel):
    """Result of mapping a raw location string to canonical form."""

    model_config = ConfigDict(strict=True)

    canonical_location: str
    confidence: float
    matched_from: str


class SessionContext(BaseModel):
    """User session context and memory."""

    model_config = ConfigDict(strict=True)

    user_id: str
    preferences: dict[str, str] = {}
    recent_queries: list[str] = []
    last_employee_lookup: str | None = None
    last_location_lookup: str | None = None
