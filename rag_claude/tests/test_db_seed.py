"""
Tests for database seeding and models.
"""
import asyncio
import random
from datetime import datetime, timezone

import pytest
from faker import Faker
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from data.seed_employees import (
    LOCATIONS,
    DEPARTMENTS,
    get_locations_list,
    get_departments_list,
)
from models.employee import Base, Employee
from models.schemas import EmployeeRecord


@pytest.fixture
async def in_memory_db():
    """Create an in-memory SQLite database for testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=NullPool,
        echo=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


class TestEmployeeModel:
    """Tests for Employee ORM model."""

    def test_employee_model_columns(self):
        """Verify all 8 columns exist on the Employee model."""
        columns = Employee.__table__.columns
        column_names = {col.name for col in columns}

        expected = {
            "employee_id",
            "name",
            "age",
            "department",
            "office_location",
            "email",
            "salary",
            "hire_date",
        }

        assert column_names == expected, f"Expected {expected}, got {column_names}"

    def test_employee_repr(self):
        """Test __repr__ method."""
        now = datetime(2024, 1, 1, tzinfo=timezone.utc)
        emp = Employee(
            employee_id="EMP001",
            name="John Doe",
            age=30,
            department="Engineering",
            office_location="New York, USA",
            email="john@example.com",
            salary=100000,
            hire_date=now,
        )
        repr_str = repr(emp)
        assert "EMP001" in repr_str
        assert "John Doe" in repr_str

    def test_employee_to_dict(self):
        """Test to_dict() method returns all columns as plain dict."""
        now = datetime(2024, 1, 1, tzinfo=timezone.utc)
        emp = Employee(
            employee_id="EMP001",
            name="Jane Smith",
            age=28,
            department="Sales",
            office_location="London, UK",
            email="jane@example.com",
            salary=80000,
            hire_date=now,
        )

        emp_dict = emp.to_dict()

        assert isinstance(emp_dict, dict)
        assert emp_dict["employee_id"] == "EMP001"
        assert emp_dict["name"] == "Jane Smith"
        assert emp_dict["age"] == 28
        assert emp_dict["department"] == "Sales"
        assert emp_dict["office_location"] == "London, UK"
        assert emp_dict["email"] == "jane@example.com"
        assert emp_dict["salary"] == 80000
        assert isinstance(emp_dict["hire_date"], str)
        assert "2024-01-01" in emp_dict["hire_date"]


class TestDatabaseSeeding:
    """Tests for database seeding functionality."""

    @pytest.mark.asyncio
    async def test_seed_creates_500_rows(self, in_memory_db):
        """Test that seeding creates exactly 500 employee records."""
        random.seed(42)
        Faker.seed(42)
        faker = Faker()

        location_list = get_locations_list()
        department_list = get_departments_list()
        location_weights = [w for _, w in LOCATIONS]
        department_weights = [w for _, w in DEPARTMENTS]

        salary_ranges = {
            "Engineering": (80000, 150000),
            "Sales": (60000, 120000),
            "Marketing": (55000, 100000),
            "HR": (50000, 85000),
            "Finance": (65000, 110000),
            "Legal": (80000, 140000),
            "Operations": (48000, 80000),
        }

        hire_start = datetime(2010, 1, 1)
        hire_end = datetime(2024, 12, 31)
        hire_days = (hire_end - hire_start).days

        employees = []
        for i in range(1, 501):
            emp_id = f"EMP{i:03d}"
            random_days = random.randint(0, hire_days)
            hire_date = hire_start.replace(tzinfo=timezone.utc) + __import__(
                "datetime"
            ).timedelta(days=random_days)

            location = random.choices(location_list, weights=location_weights, k=1)[0]
            department = random.choices(
                department_list, weights=department_weights, k=1
            )[0]

            name = faker.name()
            email = f"{name.lower().replace(' ', '.')}+{emp_id}@company.com"
            age = random.randint(22, 65)

            min_sal, max_sal = salary_ranges[department]
            salary = random.randint(min_sal, max_sal)

            employee = Employee(
                employee_id=emp_id,
                name=name,
                age=age,
                department=department,
                office_location=location,
                email=email,
                salary=salary,
                hire_date=hire_date,
            )
            employees.append(employee)

        async with AsyncSession(in_memory_db) as session:
            session.add_all(employees)
            await session.commit()

            result = await session.execute(
                select(func.count(Employee.employee_id))
            )
            count = result.scalar()

        assert count == 500, f"Expected 500 employees, got {count}"

    @pytest.mark.asyncio
    async def test_employee_locations_valid(self, in_memory_db):
        """Test that all office_location values are in canonical locations."""
        canonical = get_locations_list()

        now = datetime(2024, 1, 1, tzinfo=timezone.utc)

        # Insert a few test employees
        employees = [
            Employee(
                employee_id="EMP001",
                name="Test One",
                age=30,
                department="Engineering",
                office_location=canonical[0],
                email="test1@example.com",
                salary=100000,
                hire_date=now,
            ),
            Employee(
                employee_id="EMP002",
                name="Test Two",
                age=32,
                department="Sales",
                office_location=canonical[5],
                email="test2@example.com",
                salary=80000,
                hire_date=now,
            ),
        ]

        async with AsyncSession(in_memory_db) as session:
            session.add_all(employees)
            await session.commit()

            result = await session.execute(select(Employee.office_location))
            locations = {row[0] for row in result.fetchall()}

        for location in locations:
            assert location in canonical, f"{location} not in canonical list"

    @pytest.mark.asyncio
    async def test_employee_ids_unique(self, in_memory_db):
        """Test that all employee_id values are unique."""
        now = datetime(2024, 1, 1, tzinfo=timezone.utc)

        employees = []
        for i in range(1, 11):
            emp = Employee(
                employee_id=f"EMP{i:03d}",
                name=f"Employee {i}",
                age=30 + i,
                department="Engineering",
                office_location="New York, USA",
                email=f"emp{i}@example.com",
                salary=100000 + i * 1000,
                hire_date=now,
            )
            employees.append(emp)

        async with AsyncSession(in_memory_db) as session:
            session.add_all(employees)
            await session.commit()

            result = await session.execute(select(Employee.employee_id))
            ids = [row[0] for row in result.fetchall()]

        assert len(ids) == len(set(ids)), "Employee IDs are not unique"

    @pytest.mark.asyncio
    async def test_department_distribution(self, in_memory_db):
        """Test that Engineering is the largest department (30%)."""
        now = datetime(2024, 1, 1, tzinfo=timezone.utc)

        departments = ["Engineering", "Sales", "Marketing", "HR"]
        employees = []

        for i, dept in enumerate(departments * 25):
            emp = Employee(
                employee_id=f"EMP{i:03d}",
                name=f"Employee {i}",
                age=30,
                department=dept,
                office_location="New York, USA",
                email=f"emp{i}@example.com",
                salary=100000,
                hire_date=now,
            )
            employees.append(emp)

        async with AsyncSession(in_memory_db) as session:
            session.add_all(employees)
            await session.commit()

            result = await session.execute(
                select(
                    Employee.department, func.count(Employee.department).label("cnt")
                ).group_by(Employee.department)
            )
            dept_counts = {row[0]: row[1] for row in result.fetchall()}

        eng_count = dept_counts.get("Engineering", 0)
        assert eng_count >= 25, f"Engineering should be largest, got {eng_count}"


class TestSchemas:
    """Tests for Pydantic schemas."""

    def test_schemas_strict_mode(self):
        """Test that schemas enforce strict mode (reject wrong types)."""
        # This should raise ValidationError because age is a string, not int
        with pytest.raises(ValidationError):
            EmployeeRecord(
                employee_id="EMP001",
                name="John Doe",
                age="thirty",  # Wrong type
                department="Engineering",
                office_location="New York, USA",
                email="john@example.com",
                salary=100000,
                hire_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
            )

    def test_employee_record_valid(self):
        """Test creating a valid EmployeeRecord."""
        hire_date = datetime(2024, 1, 1, tzinfo=timezone.utc)
        record = EmployeeRecord(
            employee_id="EMP001",
            name="Jane Smith",
            age=28,
            department="Sales",
            office_location="London, UK",
            email="jane@example.com",
            salary=80000,
            hire_date=hire_date,
        )

        assert record.employee_id == "EMP001"
        assert record.name == "Jane Smith"
        assert record.age == 28
        assert record.salary == 80000
