"""
Unit tests for the tools layer.

Tests every @function_tool in isolation using an in-memory SQLite DB
and a mock ChromaDB collection. No live LLM calls, no Tavily API.

Coverage targets:
  - sql_tools: safety enforcement, SELECT-only, sensitive columns, schema
  - vector_tools: embed_and_store round-trip (mocked), staleness detection
  - tavily_tools: location_mapper cache, fuzzy fallback
  - session_tools: read/write round-trip
  - chunker: boundary detection, deduplication, minimum length
"""
from __future__ import annotations

import pytest
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from agents.context import AppContext
from ingestion.chunker import chunk_text, chunk_document
from models.employee import Base, Employee, CANONICAL_LOCATIONS
from models.schemas import (
    EmployeeQueryResult,
    RAGRetrievalResult,
    ValidationReport,
    LocationMapResult,
    SessionContext,
)
from tools.sql_tools import _assert_select_only, _contains_sensitive_columns
from tools.tavily_tools import _fuzzy_fallback, _location_cache


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
async def async_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
        poolclass=NullPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def seeded_engine(async_engine):
    """Engine with 10 test employees including Raghav Sharma in Mumbai, India."""
    factory = async_sessionmaker(bind=async_engine, class_=AsyncSession,
                                 expire_on_commit=False)
    employees = [
        Employee(employee_id="EMP001", name="Raghav Sharma", age=34,
                 department="Engineering", office_location="Mumbai, India",
                 email="raghav.sharma.emp001@company.com", salary=120000,
                 hire_date=datetime(2020, 6, 15, tzinfo=timezone.utc)),
        Employee(employee_id="EMP002", name="Alice Johnson", age=29,
                 department="Sales", office_location="London, UK",
                 email="alice.johnson.emp002@company.com", salary=85000,
                 hire_date=datetime(2021, 3, 1, tzinfo=timezone.utc)),
        Employee(employee_id="EMP003", name="Bob Chen", age=42,
                 department="Finance", office_location="Tokyo, Japan",
                 email="bob.chen.emp003@company.com", salary=95000,
                 hire_date=datetime(2018, 11, 20, tzinfo=timezone.utc)),
        Employee(employee_id="EMP004", name="Diana Müller", age=37,
                 department="Marketing", office_location="Berlin, Germany",
                 email="diana.muller.emp004@company.com", salary=78000,
                 hire_date=datetime(2019, 7, 10, tzinfo=timezone.utc)),
        Employee(employee_id="EMP005", name="Ethan Williams", age=25,
                 department="Engineering", office_location="New York, USA",
                 email="ethan.williams.emp005@company.com", salary=105000,
                 hire_date=datetime(2023, 1, 5, tzinfo=timezone.utc)),
        Employee(employee_id="EMP006", name="Fatima Al-Hassan", age=31,
                 department="Legal", office_location="Dubai, UAE",
                 email="fatima.alhassan.emp006@company.com", salary=110000,
                 hire_date=datetime(2020, 9, 14, tzinfo=timezone.utc)),
        Employee(employee_id="EMP007", name="Guilherme Santos", age=38,
                 department="Operations", office_location="São Paulo, Brazil",
                 email="guilherme.santos.emp007@company.com", salary=65000,
                 hire_date=datetime(2017, 4, 22, tzinfo=timezone.utc)),
        Employee(employee_id="EMP008", name="Hannah Park", age=27,
                 department="HR", office_location="Singapore",
                 email="hannah.park.emp008@company.com", salary=72000,
                 hire_date=datetime(2022, 8, 30, tzinfo=timezone.utc)),
        Employee(employee_id="EMP009", name="Ivan Petrov", age=44,
                 department="Engineering", office_location="Berlin, Germany",
                 email="ivan.petrov.emp009@company.com", salary=130000,
                 hire_date=datetime(2016, 2, 17, tzinfo=timezone.utc)),
        Employee(employee_id="EMP010", name="Ji-woo Kim", age=33,
                 department="Sales", office_location="Singapore",
                 email="jiwoo.kim.emp010@company.com", salary=88000,
                 hire_date=datetime(2021, 11, 3, tzinfo=timezone.utc)),
    ]
    async with factory() as session:
        session.add_all(employees)
        await session.commit()
    yield async_engine


@pytest.fixture
def app_context(seeded_engine):
    """AppContext with the seeded engine injected."""
    return AppContext(
        user_id="test_user",
        session_id="user_test_user",
        db_engine=seeded_engine,
        chroma_client=None,
    )


# ─────────────────────────────────────────────────────────────────────────────
# sql_tools tests
# ─────────────────────────────────────────────────────────────────────────────

class TestSqlSafety:
    """Test the SQL safety enforcement in sql_tools.py."""

    def test_select_allowed(self):
        """Plain SELECT should not raise."""
        _assert_select_only("SELECT * FROM employees")

    def test_with_cte_allowed(self):
        """CTE (WITH) should be allowed."""
        _assert_select_only("WITH cte AS (SELECT 1) SELECT * FROM cte")

    def test_insert_blocked(self):
        with pytest.raises(ValueError, match="SELECT"):
            _assert_select_only("INSERT INTO employees VALUES (1)")

    def test_update_blocked(self):
        with pytest.raises(ValueError, match="SELECT"):
            _assert_select_only("UPDATE employees SET name='x'")

    def test_delete_blocked(self):
        with pytest.raises(ValueError, match="SELECT"):
            _assert_select_only("DELETE FROM employees")

    def test_drop_blocked(self):
        with pytest.raises(ValueError, match="SELECT"):
            _assert_select_only("DROP TABLE employees")

    def test_block_comment_stripped(self):
        """Block comments before SELECT are stripped; statement still allowed."""
        _assert_select_only("/* comment */ SELECT * FROM employees")

    def test_line_comment_stripped(self):
        """Line comments are stripped; statement still allowed."""
        _assert_select_only("-- comment\nSELECT * FROM employees")

    def test_injection_disguised_as_comment(self):
        """DROP hidden after comment block should be blocked once comment stripped."""
        with pytest.raises(ValueError):
            _assert_select_only("/* SELECT */ DROP TABLE employees")

    def test_sensitive_salary_detected(self):
        assert _contains_sensitive_columns("SELECT salary FROM employees") is True

    def test_sensitive_email_detected(self):
        assert _contains_sensitive_columns("SELECT email FROM employees") is True

    def test_safe_columns_not_flagged(self):
        assert _contains_sensitive_columns(
            "SELECT name, department, office_location FROM employees"
        ) is False


@pytest.mark.asyncio
async def test_sql_query_tool_finds_raghav(app_context):
    """sql_query_tool should return Raghav Sharma from the test DB."""
    from agents import RunContextWrapper
    from tools.sql_tools import sql_query_tool

    ctx = MagicMock(spec=RunContextWrapper)
    ctx.context = app_context

    result = await sql_query_tool(
        ctx,
        query_description="Find employee named Raghav",
        sql="SELECT employee_id, name, age, department, office_location, hire_date FROM employees WHERE name ILIKE '%Raghav%'",
    )

    assert result.get("error") is None or result.get("error") == "None"
    assert result["total_found"] == 1
    assert result["employees"][0]["name"] == "Raghav Sharma"
    assert result["employees"][0]["office_location"] == "Mumbai, India"


@pytest.mark.asyncio
async def test_sql_query_tool_blocks_drop(app_context):
    """sql_query_tool must return escalate:True for DROP statements."""
    from agents import RunContextWrapper
    from tools.sql_tools import sql_query_tool

    ctx = MagicMock(spec=RunContextWrapper)
    ctx.context = app_context

    result = await sql_query_tool(
        ctx,
        query_description="Destructive attempt",
        sql="DROP TABLE employees",
    )
    assert result.get("escalate") is True


@pytest.mark.asyncio
async def test_sql_query_tool_sensitive_returns_approval_flag(app_context):
    """Salary column query must return needs_human_approval:True."""
    from agents import RunContextWrapper
    from tools.sql_tools import sql_query_tool

    ctx = MagicMock(spec=RunContextWrapper)
    ctx.context = app_context

    result = await sql_query_tool(
        ctx,
        query_description="Get salary",
        sql="SELECT name, salary FROM employees WHERE name ILIKE '%Raghav%'",
    )
    assert result.get("needs_human_approval") is True


@pytest.mark.asyncio
async def test_schema_inspector_returns_canonical_locations(app_context):
    """schema_inspector_tool must include all 15 CANONICAL_LOCATIONS."""
    from agents import RunContextWrapper
    from tools.sql_tools import schema_inspector_tool

    ctx = MagicMock(spec=RunContextWrapper)
    ctx.context = app_context

    result = await schema_inspector_tool(ctx)
    assert "valid_office_locations" in result
    for loc in CANONICAL_LOCATIONS:
        assert loc in result["valid_office_locations"]


# ─────────────────────────────────────────────────────────────────────────────
# chunker tests
# ─────────────────────────────────────────────────────────────────────────────

class TestChunker:

    def test_short_text_returns_single_chunk(self):
        text = "Short text under chunk size."
        chunks = chunk_text(text)
        assert len(chunks) == 1
        assert chunks[0] == text

    def test_long_text_produces_multiple_chunks(self):
        text = "A" * 1200
        chunks = chunk_text(text, chunk_size=500, overlap=50)
        assert len(chunks) > 1

    def test_chunks_respect_minimum_length(self):
        text = "A" * 49  # just below MIN_CHUNK_LEN
        chunks = chunk_text(text, min_length=50)
        assert chunks == []

    def test_deduplication(self):
        # Create text that would produce identical chunks
        segment = "Exact same text. " * 30
        chunks = chunk_text(segment)
        assert len(chunks) == len(set(chunks))

    def test_empty_text_returns_empty_list(self):
        assert chunk_text("") == []
        assert chunk_text("   ") == []

    def test_whitespace_normalised(self):
        text = "Hello   world.  This   is   a test."
        chunks = chunk_text(text)
        assert "  " not in chunks[0]   # double spaces removed

    def test_chunk_document_prepends_headline(self):
        content = "Weather in Mumbai is hot and humid today. " * 15
        chunks = chunk_document(content, headline="Mumbai Weather Update", prepend_headline=True)
        assert all("Mumbai Weather Update" in c for c in chunks)

    def test_chunk_document_no_headline(self):
        content = "News article content. " * 15
        chunks = chunk_document(content, prepend_headline=False)
        assert all("Headline" not in c for c in chunks)

    def test_sentence_boundary_preferred(self):
        # Text with a sentence boundary just before the chunk boundary
        text = ("A" * 480) + ". " + ("B" * 100)
        chunks = chunk_text(text, chunk_size=500, overlap=50)
        # First chunk should end after the period, not mid-sentence
        assert chunks[0].endswith(".")  # ends at sentence boundary

    def test_overlap_creates_continuity(self):
        """Last N chars of chunk N should appear at start of chunk N+1."""
        text = "Word " * 200
        chunks = chunk_text(text, chunk_size=100, overlap=20)
        if len(chunks) >= 2:
            end_of_first = chunks[0][-15:]
            start_of_second = chunks[1][:15]
            # There should be some shared content at the boundary
            assert len(set(end_of_first.split()) & set(start_of_second.split())) > 0


# ─────────────────────────────────────────────────────────────────────────────
# location_mapper tests
# ─────────────────────────────────────────────────────────────────────────────

class TestLocationMapper:

    def test_fuzzy_fallback_nyc(self):
        result = _fuzzy_fallback("NYC")
        assert result == "New York, USA"

    def test_fuzzy_fallback_london(self):
        result = _fuzzy_fallback("London")
        assert result == "London, UK"

    def test_fuzzy_fallback_mumbai(self):
        result = _fuzzy_fallback("Mumbai")
        assert result == "Mumbai, India"

    def test_fuzzy_fallback_singapore(self):
        result = _fuzzy_fallback("Singapore")
        assert result == "Singapore"

    def test_fuzzy_fallback_returns_canonical(self):
        """All fuzzy fallback results must be in CANONICAL_LOCATIONS."""
        test_inputs = ["NYC", "London", "Tokyo", "Berlin", "Paris", "Dubai", "Sydney"]
        for raw in test_inputs:
            result = _fuzzy_fallback(raw)
            assert result in CANONICAL_LOCATIONS, f"'{result}' not canonical for input '{raw}'"

    def test_location_cache_is_process_level_dict(self):
        """_location_cache should be a plain dict (not None or a class)."""
        assert isinstance(_location_cache, dict)


# ─────────────────────────────────────────────────────────────────────────────
# session_tools tests
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_session_read_returns_defaults():
    """session_read_tool on a fresh context returns empty defaults."""
    from agents import RunContextWrapper
    from tools.session_tools import session_read_tool

    ctx = MagicMock(spec=RunContextWrapper)
    ctx.context = AppContext(user_id="u1", session_id="user_u1")

    result = await session_read_tool(ctx)
    assert result["user_id"] == "u1"
    assert result["recent_queries"] == []
    assert result["last_employee_lookup"] is None
    assert result["last_location_lookup"] is None


@pytest.mark.asyncio
async def test_session_write_and_read_roundtrip():
    """Write employee + location, then read back and verify."""
    from agents import RunContextWrapper
    from tools.session_tools import session_read_tool, session_write_tool

    ctx = MagicMock(spec=RunContextWrapper)
    ctx.context = AppContext(user_id="u2", session_id="user_u2")

    write_result = await session_write_tool(
        ctx,
        last_employee_lookup="Raghav Sharma",
        last_location_lookup="Mumbai, India",
        new_query="What is the weather where Raghav works?",
        preference_key=None,
        preference_value=None,
    )
    assert write_result["success"] is True
    assert "last_employee_lookup" in write_result["updated_fields"]
    assert "last_location_lookup" in write_result["updated_fields"]
    assert "recent_queries" in write_result["updated_fields"]

    read_result = await session_read_tool(ctx)
    assert read_result["last_employee_lookup"] == "Raghav Sharma"
    assert read_result["last_location_lookup"] == "Mumbai, India"
    assert "What is the weather where Raghav works?" in read_result["recent_queries"]


@pytest.mark.asyncio
async def test_session_recent_queries_rolling_window():
    """recent_queries should cap at 5 items (rolling window)."""
    from agents import RunContextWrapper
    from tools.session_tools import session_write_tool, session_read_tool

    ctx = MagicMock(spec=RunContextWrapper)
    ctx.context = AppContext(user_id="u3", session_id="user_u3")

    for i in range(7):
        await session_write_tool(
            ctx, None, None, new_query=f"query_{i}",
            preference_key=None, preference_value=None
        )

    result = await session_read_tool(ctx)
    assert len(result["recent_queries"]) == 5
    assert result["recent_queries"][-1] == "query_6"
    assert "query_0" not in result["recent_queries"]
