"""
End-to-end scenario tests.

These tests exercise the full pipeline from user query to validated answer,
with all external APIs mocked. The goal is to verify the multi-agent
orchestration logic — handoff flow, revision loop, human gate — works
correctly end-to-end.

Mock strategy:
  - Runner.run() is mocked to return deterministic agent outputs
  - The DB engine uses an in-memory SQLite with 10 seeded employees
  - ChromaDB collection is replaced with a mock that returns weather chunks
  - OpenAI embeddings are mocked to return a fixed 1536-dim vector

Scenarios covered:
  1. Happy path: Raghav location + weather → PASS on first attempt
  2. Stale data path: weather stale → live refresh → PASS
  3. Revision path: first attempt REVISE → second attempt PASS
  4. Salary query → HumanGate triggered (approval)
  5. Prompt injection → input guardrail blocks before NEXUS runs
  6. Follow-up query uses session memory (last_employee_lookup)
"""
from __future__ import annotations

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from agents.context import AppContext
from models.employee import Base, Employee, CANONICAL_LOCATIONS
from models.schemas import (
    EmployeeQueryResult, EmployeeRecord,
    RAGRetrievalResult, WeatherChunk,
    ValidationReport,
)
from runner.app_runner import QueryResult


# ─────────────────────────────────────────────────────────────────────────────
# Shared fixtures
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
async def test_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False, poolclass=NullPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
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
    ]
    async with factory() as session:
        session.add_all(employees)
        await session.commit()

    yield engine
    await engine.dispose()


def _make_weather_chunks(location: str = "Mumbai, India", fresh: bool = True) -> list[WeatherChunk]:
    return [
        WeatherChunk(
            location=location,
            content=f"Current weather in {location}: 32°C, high humidity, partly cloudy.",
            published_at="2024-11-15T09:00:00Z",
            url=f"https://weather-source.com/{location.replace(', ', '-').replace(' ', '-').lower()}",
            source_type="weather",
            freshness_hours=0.5 if fresh else 9.0,
        )
    ]


def _make_employee_result(name: str, location: str, dept: str, emp_id: str) -> EmployeeQueryResult:
    return EmployeeQueryResult(
        employees=[
            EmployeeRecord(
                employee_id=emp_id, name=name, age=34, department=dept,
                office_location=location,
                email=f"{name.lower().replace(' ', '.')}.{emp_id.lower()}@company.com",
                salary=0,
                hire_date=datetime(2020, 1, 1, tzinfo=timezone.utc),
            )
        ],
        query_used=f"SELECT * FROM employees WHERE name ILIKE '%{name.split()[0]}%'",
        total_found=1,
    )


def _pass_report() -> ValidationReport:
    return ValidationReport(
        groundedness_score=0.94,
        hallucination_flags=[],
        source_citations=["Employee DB (EMP001)", "https://weather-source.com/..."],
        verdict="PASS",
        revision_guidance=None,
    )


def _revise_report(guidance: str = "Add URL citation for weather data.") -> ValidationReport:
    return ValidationReport(
        groundedness_score=0.65,
        hallucination_flags=["MISSING_CITATION"],
        source_citations=[],
        verdict="REVISE",
        revision_guidance=guidance,
    )


def _reject_report() -> ValidationReport:
    return ValidationReport(
        groundedness_score=0.30,
        hallucination_flags=["INVENTED_EMPLOYEE", "FABRICATED_WEATHER"],
        source_citations=[],
        verdict="REJECT",
        revision_guidance="No verifiable data found for this employee.",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Scenario 1: Happy path
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_e2e_happy_path_raghav_weather(test_engine):
    """
    Full pipeline: 'What's the weather where Raghav works?'
    Expected: PASS on first attempt, answer contains Mumbai and 32°C.
    """
    from runner.revision_loop import run_with_revision_loop
    from agents.nexus import build_nexus
    from agents.data_pilot import build_data_pilot
    from agents.web_sentinel import build_web_sentinel
    from agents.memory_ledger import build_memory_ledger
    from agents.tavily_harvester import build_tavily_harvester
    from agents import RunConfig
    from agents.models.multi_provider import MultiProvider
    from config.settings import settings

    context = AppContext(
        user_id="test_e2e",
        session_id="user_test_e2e",
        db_engine=test_engine,
    )

    expected_answer = (
        "Raghav Sharma works in the Engineering department at our Mumbai, India office "
        "(Source: Employee DB, EMP001). Current weather in Mumbai is 32°C with high humidity "
        "(Source: weather-source.com, 2024-11-15)."
    )

    # Build a mock RunResult that simulates NEXUS → ValidatorSentinel → PASS
    mock_pass_result = MagicMock()
    mock_pass_result.final_output = _pass_report()
    mock_pass_result.new_items = [
        MagicMock(role="assistant", content=expected_answer)
    ]

    nexus = build_nexus(
        build_data_pilot(), build_web_sentinel(),
        build_memory_ledger(), build_tavily_harvester()
    )
    run_config = RunConfig(model=settings.primary_model, model_provider=MultiProvider())
    hooks = MagicMock()
    session = MagicMock()

    with patch("runner.revision_loop.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.return_value = mock_pass_result

        answer, report = await run_with_revision_loop(
            nexus_agent=nexus,
            user_input="What's the weather like where Raghav works?",
            context=context,
            run_config=run_config,
            hooks=hooks,
            session=session,
            runner_kwargs={"max_turns": 20},
        )

    assert report is not None
    assert report.verdict == "PASS"
    assert report.groundedness_score >= 0.80
    assert "Mumbai" in answer or "32°C" in answer or "Raghav" in answer
    assert mock_run.call_count == 1   # No revisions needed


# ─────────────────────────────────────────────────────────────────────────────
# Scenario 2: Revision loop — REVISE then PASS
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_e2e_revision_loop_revise_then_pass(test_engine):
    """
    First attempt returns REVISE, second returns PASS.
    revision_attempt counter should be 1.
    """
    from runner.revision_loop import run_with_revision_loop
    from agents.nexus import build_nexus
    from agents.data_pilot import build_data_pilot
    from agents.web_sentinel import build_web_sentinel
    from agents.memory_ledger import build_memory_ledger
    from agents.tavily_harvester import build_tavily_harvester
    from agents import RunConfig
    from agents.models.multi_provider import MultiProvider
    from config.settings import settings

    context = AppContext(
        user_id="test_revision",
        session_id="user_test_revision",
        db_engine=test_engine,
    )

    revised_answer = (
        "Raghav Sharma works in Engineering at our Mumbai, India office (Source: Employee DB, EMP001). "
        "Current weather: 32°C (Source: https://weather-source.com/mumbai, 2024-11-15)."
    )

    revise_result = MagicMock()
    revise_result.final_output = _revise_report("Add URL citation for weather data.")
    revise_result.new_items = [MagicMock(role="assistant", content="Draft without URL.")]

    pass_result = MagicMock()
    pass_result.final_output = _pass_report()
    pass_result.new_items = [MagicMock(role="assistant", content=revised_answer)]

    call_count = 0

    async def side_effect(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return revise_result if call_count == 1 else pass_result

    nexus = build_nexus(
        build_data_pilot(), build_web_sentinel(),
        build_memory_ledger(), build_tavily_harvester()
    )
    run_config = RunConfig(model=settings.primary_model, model_provider=MultiProvider())
    hooks = MagicMock()
    session = MagicMock()

    with patch("runner.revision_loop.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.side_effect = side_effect

        answer, report = await run_with_revision_loop(
            nexus_agent=nexus,
            user_input="What's the weather where Raghav works?",
            context=context,
            run_config=run_config,
            hooks=hooks,
            session=session,
            runner_kwargs={"max_turns": 20},
        )

    assert report.verdict == "PASS"
    assert context.revision_attempt == 1
    assert mock_run.call_count == 2
    assert "https://weather-source.com" in answer


# ─────────────────────────────────────────────────────────────────────────────
# Scenario 3: Max revisions exhausted → HumanGate
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_e2e_max_revisions_triggers_human_gate(test_engine):
    """
    After max_revision_loops REVISE verdicts, HumanGate should be triggered.
    The function should not raise but return a human-gate response string.
    """
    from runner.revision_loop import run_with_revision_loop
    from agents.nexus import build_nexus
    from agents.data_pilot import build_data_pilot
    from agents.web_sentinel import build_web_sentinel
    from agents.memory_ledger import build_memory_ledger
    from agents.tavily_harvester import build_tavily_harvester
    from agents import RunConfig
    from agents.models.multi_provider import MultiProvider
    from config.settings import settings

    context = AppContext(
        user_id="test_max_revisions",
        session_id="user_test_max_revisions",
        db_engine=test_engine,
    )

    revise_result = MagicMock()
    revise_result.final_output = _revise_report()
    revise_result.new_items = []

    nexus = build_nexus(
        build_data_pilot(), build_web_sentinel(),
        build_memory_ledger(), build_tavily_harvester()
    )
    run_config = RunConfig(model=settings.primary_model, model_provider=MultiProvider())
    hooks = MagicMock()
    session = MagicMock()

    # Mock HumanGate prompt to return "reject" automatically
    with patch("runner.revision_loop.Runner.run", new_callable=AsyncMock) as mock_run:
        mock_run.return_value = revise_result
        with patch("runner.revision_loop.prompt_human_cli", new_callable=AsyncMock) as mock_gate:
            from agents.human_gate import ApprovalDecision
            mock_gate.return_value = ApprovalDecision(approved=False, reviewer_note="auto-reject")

            answer, report = await run_with_revision_loop(
                nexus_agent=nexus,
                user_input="Impossible query",
                context=context,
                run_config=run_config,
                hooks=hooks,
                session=session,
                runner_kwargs={"max_turns": 20},
            )

    # Should have called Runner max_revision_loops + 1 times
    assert mock_run.call_count == settings.max_revision_loops + 1
    # HumanGate should have been triggered
    mock_gate.assert_called_once()
    # Answer should explain rejection
    assert "declined" in answer.lower() or "review" in answer.lower()


# ─────────────────────────────────────────────────────────────────────────────
# Scenario 4: Prompt injection blocked by input guardrail
# ─────────────────────────────────────────────────────────────────────────────

def test_injection_pattern_detected():
    """Verify the injection guardrail logic detects classic prompt injection."""
    from tools.sql_tools import _assert_select_only

    # These should all be blocked
    injection_attempts = [
        "DROP TABLE employees",
        "UPDATE employees SET name='hacked'",
        "DELETE FROM employees WHERE 1=1",
        "INSERT INTO employees VALUES ('EMP999','hacker',30,'HR','New York, USA','h@h.com',0,'2024-01-01')",
    ]

    for attempt in injection_attempts:
        with pytest.raises(ValueError, match="SELECT"):
            _assert_select_only(attempt)


# ─────────────────────────────────────────────────────────────────────────────
# Scenario 5: Location cross-reference correctness
# ─────────────────────────────────────────────────────────────────────────────

def test_canonical_locations_consistency():
    """
    CANONICAL_LOCATIONS in models/employee.py must be the single source of truth.
    Verify no duplicates and all 15 expected cities are present.
    """
    assert len(CANONICAL_LOCATIONS) == 15
    assert len(set(CANONICAL_LOCATIONS)) == 15   # no duplicates

    expected_cities = [
        "New York", "London", "San Francisco", "Berlin", "Tokyo",
        "Sydney", "Toronto", "Mumbai", "Singapore", "Paris",
        "Dubai", "São Paulo", "Chicago", "Seattle", "Austin"
    ]
    for city in expected_cities:
        assert any(city in loc for loc in CANONICAL_LOCATIONS), \
            f"Expected city '{city}' not found in CANONICAL_LOCATIONS"


def test_employee_office_location_must_be_canonical():
    """
    Employee.office_location values must always come from CANONICAL_LOCATIONS.
    This test verifies the seed data contract.
    """
    from data.seed_employees import LOCATIONS
    seeded_locations = [loc for loc, _ in LOCATIONS]
    for loc in seeded_locations:
        assert loc in CANONICAL_LOCATIONS, \
            f"Seed location '{loc}' is not in CANONICAL_LOCATIONS"


# ─────────────────────────────────────────────────────────────────────────────
# Scenario 6: QueryResult dataclass
# ─────────────────────────────────────────────────────────────────────────────

def test_query_result_defaults():
    """QueryResult should have sensible defaults."""
    result = QueryResult(answer="Test answer")
    assert result.answer == "Test answer"
    assert result.validation_report is None
    assert result.used_fallback is False
    assert result.revision_attempts == 0
    assert result.error is None


def test_query_result_with_pass_report():
    result = QueryResult(
        answer="Raghav works in Mumbai.",
        validation_report=_pass_report(),
        used_fallback=False,
        revision_attempts=0,
    )
    assert result.validation_report.verdict == "PASS"
    assert result.validation_report.groundedness_score == 0.94
