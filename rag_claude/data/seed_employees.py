"""
Seed script to populate Employee table with 500 realistic records.

Run with: python -m data.seed_employees
"""
import asyncio
import random
from datetime import datetime, timedelta

import structlog
from faker import Faker
from rich.console import Console
from rich.table import Table
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from db.engine import get_engine, create_all_tables
from db.session_factory import get_db_session
from models.employee import Employee

logger = structlog.get_logger(__name__)
console = Console()

# Canonical locations with realistic distribution weights
LOCATIONS = [
    ("New York, USA", 0.12),
    ("London, UK", 0.10),
    ("San Francisco, USA", 0.10),
    ("Berlin, Germany", 0.07),
    ("Tokyo, Japan", 0.07),
    ("Sydney, Australia", 0.06),
    ("Toronto, Canada", 0.06),
    ("Mumbai, India", 0.08),
    ("Singapore", 0.06),
    ("Paris, France", 0.06),
    ("Dubai, UAE", 0.05),
    ("São Paulo, Brazil", 0.04),
    ("Chicago, USA", 0.05),
    ("Seattle, USA", 0.05),
    ("Austin, USA", 0.03),
]

DEPARTMENTS = [
    ("Engineering", 0.30),
    ("Sales", 0.20),
    ("Marketing", 0.15),
    ("HR", 0.10),
    ("Finance", 0.10),
    ("Legal", 0.08),
    ("Operations", 0.07),
]

SALARY_RANGES = {
    "Engineering": (80000, 150000),
    "Sales": (60000, 120000),
    "Marketing": (55000, 100000),
    "HR": (50000, 85000),
    "Finance": (65000, 110000),
    "Legal": (80000, 140000),
    "Operations": (48000, 80000),
}


def get_locations_list() -> list[str]:
    """Return list of canonical locations (without weights)."""
    return [loc for loc, _ in LOCATIONS]


def get_departments_list() -> list[str]:
    """Return list of departments (without weights)."""
    return [dept for dept, _ in DEPARTMENTS]


async def count_employees(session: AsyncSession) -> int:
    """Get current count of employees in database."""
    result = await session.execute(select(func.count(Employee.employee_id)))
    return result.scalar() or 0


async def seed_employees() -> None:
    """Main seeding function."""
    # Setup
    random.seed(42)
    Faker.seed(42)
    faker = Faker()

    # Initialize database
    engine = await get_engine()
    await create_all_tables(engine)
    logger.info("database_initialized")

    # Check if already seeded
    async with AsyncSession(engine) as session:
        count = await count_employees(session)
        if count > 0:
            console.print(
                f"[yellow]Database already seeded with {count} employees. Skipping.[/yellow]"
            )
            return

    # Prepare employee data
    employees = []

    location_list = get_locations_list()
    department_list = get_departments_list()
    location_weights = [w for _, w in LOCATIONS]
    department_weights = [w for _, w in DEPARTMENTS]

    hire_start = datetime(2010, 1, 1)
    hire_end = datetime(2024, 12, 31)
    hire_days = (hire_end - hire_start).days

    for i in range(1, 501):
        emp_id = f"EMP{i:03d}"

        # Generate hire_date
        random_days = random.randint(0, hire_days)
        hire_date = hire_start + timedelta(days=random_days)

        # Pick location and department
        location = random.choices(location_list, weights=location_weights, k=1)[0]
        department = random.choices(department_list, weights=department_weights, k=1)[0]

        # Generate name and email
        name = faker.name()
        email = f"{name.lower().replace(' ', '.')}+{emp_id}@company.com"

        # Age 22-65
        age = random.randint(22, 65)

        # Salary based on department
        min_sal, max_sal = SALARY_RANGES[department]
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

    # Bulk insert
    async with AsyncSession(engine) as session:
        session.add_all(employees)
        await session.commit()
        logger.info("employees_inserted", count=len(employees))

    # Summary statistics
    async with AsyncSession(engine) as session:
        # Count by location
        location_counts = {}
        for location in location_list:
            result = await session.execute(
                select(func.count(Employee.employee_id)).where(
                    Employee.office_location == location
                )
            )
            count = result.scalar() or 0
            location_counts[location] = count

        # Count by department
        department_counts = {}
        for dept in department_list:
            result = await session.execute(
                select(func.count(Employee.employee_id)).where(
                    Employee.department == dept
                )
            )
            count = result.scalar() or 0
            department_counts[dept] = count

    # Display summary tables
    console.print("\n[bold]Employees by Location:[/bold]")
    location_table = Table(title="Location Distribution")
    location_table.add_column("Location", style="cyan")
    location_table.add_column("Count", style="magenta")
    for location in sorted(location_counts.keys()):
        location_table.add_row(location, str(location_counts[location]))
    console.print(location_table)

    console.print("\n[bold]Employees by Department:[/bold]")
    dept_table = Table(title="Department Distribution")
    dept_table.add_column("Department", style="cyan")
    dept_table.add_column("Count", style="magenta")
    for dept in sorted(department_counts.keys()):
        dept_table.add_row(dept, str(department_counts[dept]))
    console.print(dept_table)

    total = sum(location_counts.values())
    console.print(f"\n[green]Successfully seeded {total} employees![/green]")


async def main() -> None:
    """Entry point."""
    try:
        await seed_employees()
    except Exception as exc:
        logger.exception("seed_failed", error=str(exc))
        console.print(f"[red]Seeding failed: {exc}[/red]")
        raise


if __name__ == "__main__":
    asyncio.run(main())
