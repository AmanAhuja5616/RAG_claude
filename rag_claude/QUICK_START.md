# Quick Start Guide

## One-Minute Setup

```bash
# 1. Install dependencies
poetry install

# 2. Copy and configure environment
cp .env.template .env
# Edit .env: add your API keys (ANTHROPIC_API_KEY, OPENAI_API_KEY, TAVILY_API_KEY)

# 3. Seed database with 500 employees
python -m data.seed_employees

# 4. Run tests
pytest tests/ -v
```

## Project Layout

```
config/        → Settings (auto-loads from .env)
models/        → Database ORM + Pydantic schemas
db/            → Async engine, session factory
data/          → Seeding script
tests/         → Async test suite
```

## Key APIs

### Configuration
```python
from config.settings import settings

print(settings.primary_model)  # "litellm/anthropic/claude-3-5-sonnet..."
print(settings.employee_db_url_sync)  # For sync contexts
```

### Database Engine
```python
from db.engine import get_engine, create_all_tables

engine = await get_engine()
await create_all_tables(engine)
```

### Database Sessions
```python
from db.engine import get_db_session
from sqlalchemy import select
from models.employee import Employee

async with get_db_session(engine) as session:
    result = await session.execute(select(Employee))
    employees = result.scalars().all()
```

### Models
```python
from models.employee import Employee
from models.schemas import EmployeeRecord, EmployeeQueryResult

# ORM model
emp_record = EmployeeRecord(
    employee_id="EMP001",
    name="John Doe",
    age=30,
    department="Engineering",
    office_location="New York, USA",
    email="john@example.com",
    salary=120000,
    hire_date=datetime.now(),
)

# Strict validation (rejects wrong types)
try:
    bad_record = EmployeeRecord(
        employee_id="EMP001",
        name="John Doe",
        age="thirty",  # ERROR: must be int, not string
        ...
    )
except ValidationError:
    print("Validation failed!")
```

## Testing

```bash
# Run all tests
pytest tests/ -v

# Run specific test
pytest tests/test_db_seed.py::TestEmployeeModel::test_employee_model_columns -v

# Run with coverage
pytest tests/ --cov=. --cov-report=html

# Run async tests specifically
pytest tests/ -k "asyncio" -v
```

## Seeding

```bash
# Seed the database (idempotent, skips if already seeded)
python -m data.seed_employees

# Output:
# - 500 employees with realistic names
# - Employee IDs: EMP001 to EMP500
# - 15 office locations (weighted distribution)
# - 7 departments (Engineering 30%, Sales 20%, etc.)
# - Random hire dates 2010-2024
# - Department-based salary ranges
# - Rich console tables showing distribution
```

## Environment Variables

### LLM Configuration
```
PRIMARY_MODEL=litellm/anthropic/claude-3-5-sonnet-20241022
FALLBACK_MODEL=gpt-4o
LIGHTWEIGHT_MODEL=gpt-4o-mini
```

### API Keys (Required)
```
ANTHROPIC_API_KEY=sk-ant-...
OPENAI_API_KEY=sk-...
TAVILY_API_KEY=tvly-...
```

### Database
```
# SQLite (default)
EMPLOYEE_DB_URL=sqlite+aiosqlite:///data/employees.db

# PostgreSQL (alternative)
EMPLOYEE_DB_URL=postgresql+asyncpg://user:pass@localhost:5432/multiagent
```

### Safety & Validation
```
VALIDATOR_PASS_THRESHOLD=0.80        # 0.0-1.0
MAX_REVISION_LOOPS=2                 # Retry count
HUMAN_GATE_ENABLED=true              # Require human approval
```

### Data Refresh
```
WEATHER_REFRESH_HOURS=6              # Cache duration
NEWS_REFRESH_HOURS=12
TAVILY_MAX_RESULTS=10
```

## Debugging

### Enable Logging
```python
import structlog
logger = structlog.get_logger(__name__)

logger.info("event_name", key="value")
logger.warning("warning_message", error="details")
logger.exception("error_with_traceback", exc_info=True)
```

### Check Database
```python
from db.engine import get_engine
from sqlalchemy import text

engine = await get_engine()
async with engine.begin() as conn:
    result = await conn.execute(text("SELECT COUNT(*) FROM employees"))
    count = result.scalar()
    print(f"Total employees: {count}")
```

### Test In-Memory Database
```python
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from models.employee import Base

# Create temp test DB
engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    poolclass=NullPool,
    echo=True,  # Log SQL
)
async with engine.begin() as conn:
    await conn.run_sync(Base.metadata.create_all)
```

## Common Tasks

### Query Employees by Department
```python
from sqlalchemy import select
from models.employee import Employee

async with get_db_session(engine) as session:
    stmt = select(Employee).where(Employee.department == "Engineering")
    result = await session.execute(stmt)
    engineers = result.scalars().all()
```

### Get Salary Statistics
```python
from sqlalchemy import func

async with get_db_session(engine) as session:
    stmt = select(
        Employee.department,
        func.avg(Employee.salary).label("avg_salary"),
        func.min(Employee.salary).label("min_salary"),
        func.max(Employee.salary).label("max_salary"),
    ).group_by(Employee.department)
    result = await session.execute(stmt)
    stats = result.fetchall()
```

### Export to Dict
```python
emp = Employee(
    employee_id="EMP001",
    name="Jane Doe",
    age=28,
    department="Sales",
    office_location="London, UK",
    email="jane@example.com",
    salary=90000,
    hire_date=datetime.now(),
)

emp_dict = emp.to_dict()
print(emp_dict)  # Plain dict, no SQLAlchemy internals
```

## Troubleshooting

### "sqlite3.OperationalError: database is locked"
- SQLite doesn't handle concurrent writes well
- Solution: Use PostgreSQL for production or increase timeout

### "ValidationError: X must be int, not str"
- Pydantic strict mode is enabled
- Ensure all fields match the schema exactly

### "ModuleNotFoundError: No module named 'config'"
- Run from project root: `python -m data.seed_employees`
- Ensure __init__.py files exist in all packages

### Import errors in tests
- Ensure pytest is using asyncio_mode="auto"
- Check pyproject.toml [tool.pytest.ini_options]

## Next Steps

1. Add migration support (Alembic)
2. Implement RAG agents using openai-agents
3. Add ChromaDB vector indexing
4. Implement validation & grounding checks
5. Add API layer (FastAPI or similar)
6. Deploy to production

See PROJECT_SUMMARY.md for full architecture details.
