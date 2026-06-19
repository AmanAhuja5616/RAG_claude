# Complete Code Reference

This document provides a detailed reference for all code in the multi-agent RAG system.

## Architecture Overview

```
┌─────────────────────────────────────────────┐
│         Application Layer                    │
│  (Agents, RAG, Validation)                  │
└──────────────────┬──────────────────────────┘
                   │
┌──────────────────┴──────────────────────────┐
│         Data & Validation Layer             │
│  ├─ models/schemas.py (Pydantic)           │
│  └─ models/employee.py (SQLAlchemy ORM)    │
└──────────────────┬──────────────────────────┘
                   │
┌──────────────────┴──────────────────────────┐
│      Database Access Layer                  │
│  ├─ db/engine.py (Async engine factory)    │
│  └─ db/session_factory.py (Session mgmt)   │
└──────────────────┬──────────────────────────┘
                   │
┌──────────────────┴──────────────────────────┐
│      Configuration & Settings               │
│  └─ config/settings.py (Pydantic)          │
└─────────────────────────────────────────────┘
```

## Module-by-Module Breakdown

### config/settings.py

**Purpose**: Centralized configuration management

**Key Classes**:
- `Settings(BaseSettings)`: Main configuration class

**Key Methods**:
- `__init__()`: Auto-loaded from .env
- `employee_db_url_sync`: Property that converts async drivers to sync

**Fields**:
```python
# LLM Providers
anthropic_api_key: str
openai_api_key: str
litellm_log: str

# Search
tavily_api_key: str

# Storage
sqlite_db_path: str
chroma_persist_path: str
employee_db_url: str

# Agent config
primary_model: str
fallback_model: str
lightweight_model: str

# Safety
validator_pass_threshold: float
max_revision_loops: int
human_gate_enabled: bool

# Ingestion
weather_refresh_hours: int
news_refresh_hours: int
tavily_max_results: int

# Logging
log_level: str
```

**Example Usage**:
```python
from config.settings import settings

model = settings.primary_model
sync_url = settings.employee_db_url_sync
```

---

### models/employee.py

**Purpose**: SQLAlchemy ORM model for HR employee data

**Key Classes**:
- `Base(DeclarativeBase)`: Base class for all ORM models
- `Employee(Base)`: Employee table model

**Employee Columns**:
| Column | Type | Constraints | Index |
|--------|------|-------------|-------|
| employee_id | String(10) | PK | - |
| name | String(100) | NOT NULL | Yes |
| age | Integer | NOT NULL | - |
| department | String(50) | NOT NULL | Yes |
| office_location | String(100) | NOT NULL | Yes |
| email | String(120) | UNIQUE | - |
| salary | Integer | NOT NULL | - |
| hire_date | DateTime(tz) | NOT NULL | - |

**Key Methods**:
```python
def __repr__(self) -> str:
    """Return <Employee(...) representation"""

def to_dict(self) -> dict:
    """Convert to plain dict (no SQLAlchemy internals)"""
```

**Example Usage**:
```python
from models.employee import Employee
from datetime import datetime, timezone

emp = Employee(
    employee_id="EMP001",
    name="Jane Doe",
    age=28,
    department="Engineering",
    office_location="New York, USA",
    email="jane@example.com",
    salary=120000,
    hire_date=datetime.now(timezone.utc),
)

# Convert to dict
emp_dict = emp.to_dict()
# {'employee_id': 'EMP001', 'name': 'Jane Doe', ...}
```

---

### models/schemas.py

**Purpose**: Pydantic v2 validation schemas for API contracts

**Key Classes** (all with `strict=True`):

1. **EmployeeRecord**
   ```python
   employee_id: str
   name: str
   age: int
   department: str
   office_location: str
   email: str
   salary: int
   hire_date: datetime
   ```

2. **EmployeeQueryResult**
   ```python
   employees: list[EmployeeRecord]
   query_used: str           # SQL query
   total_found: int
   error: str | None
   ```

3. **WeatherChunk**
   ```python
   location: str
   content: str              # Document text
   published_at: str
   url: str
   source_type: Literal["news", "weather"]
   freshness_hours: float
   ```

4. **RAGRetrievalResult**
   ```python
   chunks: list[WeatherChunk]
   query_used: str
   total_retrieved: int
   used_live_refresh: bool
   error: str | None
   ```

5. **ValidationReport**
   ```python
   groundedness_score: float              # 0.0-1.0
   hallucination_flags: list[str]
   source_citations: list[str]
   verdict: Literal["PASS", "REVISE", "REJECT"]
   revision_guidance: str | None
   ```

6. **LocationMapResult**
   ```python
   canonical_location: str
   confidence: float                      # 0.0-1.0
   matched_from: str                      # Original input
   ```

7. **SessionContext**
   ```python
   user_id: str
   preferences: dict[str, str]
   recent_queries: list[str]
   last_employee_lookup: str | None
   last_location_lookup: str | None
   ```

**Example Usage**:
```python
from models.schemas import EmployeeRecord
from datetime import datetime, timezone
from pydantic import ValidationError

# Valid creation
record = EmployeeRecord(
    employee_id="EMP001",
    name="John Doe",
    age=30,  # Must be int
    department="Sales",
    office_location="London, UK",
    email="john@example.com",
    salary=90000,
    hire_date=datetime.now(timezone.utc),
)

# Invalid - strict mode rejects
try:
    bad_record = EmployeeRecord(
        employee_id="EMP001",
        name="John Doe",
        age="thirty",  # ERROR: must be int
        ...
    )
except ValidationError as e:
    print(e)
```

---

### db/engine.py

**Purpose**: Async SQLAlchemy engine factory with pool management

**Key Functions**:

1. **`get_engine() -> AsyncEngine`**
   - Returns cached singleton async engine
   - Detects database type from URL
   - Pool selection:
     - SQLite: `NullPool` (required for aiosqlite)
     - PostgreSQL: `AsyncAdaptedQueuePool(pool_size=10, max_overflow=20)`

2. **`create_all_tables(engine: AsyncEngine) -> None`**
   - Creates all tables from Base.metadata
   - Runs `CREATE TABLE IF NOT EXISTS` for each model

3. **`init_db() -> None`**
   - Initialize database (get engine + create tables)
   - Logs success

4. **`get_session_maker(engine: AsyncEngine) -> async_sessionmaker`**
   - Creates async session factory
   - Configures expire_on_commit=False, autoflush=False

5. **`get_db_session(engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]`**
   - Async context manager for database sessions
   - Auto-commits on success
   - Auto-rollbacks on exception
   - Always closes

**Example Usage**:
```python
from db.engine import get_engine, create_all_tables, get_db_session
from sqlalchemy import select
from models.employee import Employee

# Initialize
engine = await get_engine()
await create_all_tables(engine)

# Use session
async with get_db_session(engine) as session:
    stmt = select(Employee).where(Employee.department == "Engineering")
    result = await session.execute(stmt)
    engineers = result.scalars().all()
```

**Pool Selection Logic**:
```python
def _get_pool_class(url: str):
    """Determine pool class based on database type"""
    if "sqlite" in url:
        return NullPool
    return AsyncAdaptedQueuePool
```

---

### db/session_factory.py

**Purpose**: Simplified session factory (uses cached engine)

**Key Functions**:

1. **`get_db_session() -> AsyncGenerator[AsyncSession, None]`**
   - Async context manager
   - Uses cached engine from `get_engine()`
   - Transaction handling:
     - Try: yield session, commit
     - Except: rollback, re-raise
     - Finally: close

**Example Usage**:
```python
from db.session_factory import get_db_session
from models.employee import Employee

async with get_db_session() as session:
    result = await session.execute(select(Employee))
    employees = result.scalars().all()
```

---

### data/seed_employees.py

**Purpose**: Standalone script to seed database with 500 realistic employee records

**Key Data Structures**:

1. **LOCATIONS** (15 locations):
   ```python
   [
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
   ```

2. **DEPARTMENTS** (7 departments):
   ```python
   [
       ("Engineering", 0.30),      # Largest
       ("Sales", 0.20),
       ("Marketing", 0.15),
       ("HR", 0.10),
       ("Finance", 0.10),
       ("Legal", 0.08),
       ("Operations", 0.07),
   ]
   ```

3. **SALARY_RANGES**:
   ```python
   {
       "Engineering": (80000, 150000),
       "Sales": (60000, 120000),
       "Marketing": (55000, 100000),
       "HR": (50000, 85000),
       "Finance": (65000, 110000),
       "Legal": (80000, 140000),
       "Operations": (48000, 80000),
   }
   ```

**Key Functions**:

1. **`get_locations_list() -> list[str]`**
   - Returns canonical locations without weights

2. **`get_departments_list() -> list[str]`**
   - Returns departments without weights

3. **`count_employees(session: AsyncSession) -> int`**
   - Returns current employee count

4. **`seed_employees() -> None`**
   - Main seeding function
   - Seeds 500 employees with:
     - IDs: EMP001 to EMP500
     - Ages: 22-65
     - Locations: weighted from LOCATIONS
     - Departments: weighted from DEPARTMENTS
     - Salaries: ranges by department
     - Hire dates: 2010-2024
     - Email: derived from name + ID
   - Displays rich console tables

5. **`main() -> None`**
   - Entry point

**Execution**:
```bash
python -m data.seed_employees
```

---

### tests/test_db_seed.py

**Purpose**: Comprehensive async test suite for database layer

**Test Classes**:

1. **TestEmployeeModel**
   - `test_employee_model_columns()`: Verify 8 columns
   - `test_employee_repr()`: Test __repr__
   - `test_employee_to_dict()`: Test to_dict() method

2. **TestDatabaseSeeding**
   - `test_seed_creates_500_rows()`: Assert count == 500
   - `test_employee_locations_valid()`: All locations in canonical set
   - `test_employee_ids_unique()`: No duplicates
   - `test_department_distribution()`: Engineering is largest

3. **TestSchemas**
   - `test_schemas_strict_mode()`: Rejects wrong types
   - `test_employee_record_valid()`: Valid creation

**Fixtures**:
```python
@pytest.fixture
async def in_memory_db():
    """Create in-memory SQLite database for testing"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=NullPool,
    )
    # Create tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    yield engine
    
    await engine.dispose()
```

**Execution**:
```bash
pytest tests/ -v
pytest tests/test_db_seed.py::TestEmployeeModel -v
pytest tests/ --cov=. --cov-report=html
```

---

## Data Flow Examples

### Seeding to Query

```
1. Seeding Phase:
   - Faker generates 500 realistic employee records
   - Records inserted via bulk_add + commit
   - Rich tables display distribution

2. Query Phase:
   - await get_db_session() returns AsyncSession
   - select(Employee).where(...) builds query
   - session.execute() runs async query
   - result.scalars().all() fetches data
   - Auto-commit on context manager exit
```

### Configuration Flow

```
1. .env file exists
   ↓
2. config/settings.py loads via pydantic-settings
   ↓
3. from config.settings import settings
   ↓
4. Access settings.primary_model, settings.employee_db_url, etc.
   ↓
5. Settings used by application code
```

### Request Validation Flow

```
1. Raw data (dict, JSON, etc.)
   ↓
2. Pass to Pydantic schema (e.g., EmployeeRecord)
   ↓
3. Pydantic validates with strict=True
   ↓
4. If valid: return validated model instance
   If invalid: raise ValidationError with details
   ↓
5. Use validated data safely
```

---

## Common Patterns

### Async Database Query
```python
from db.session_factory import get_db_session
from sqlalchemy import select
from models.employee import Employee

async with get_db_session() as session:
    stmt = select(Employee).where(Employee.department == "Engineering")
    result = await session.execute(stmt)
    employees = result.scalars().all()
    return [emp.to_dict() for emp in employees]
```

### Aggregate Query
```python
from sqlalchemy import func

async with get_db_session() as session:
    stmt = select(
        Employee.department,
        func.avg(Employee.salary).label("avg_salary"),
        func.count(Employee.employee_id).label("count"),
    ).group_by(Employee.department)
    result = await session.execute(stmt)
    data = result.fetchall()
```

### Validate Input
```python
from models.schemas import EmployeeRecord
from pydantic import ValidationError

try:
    record = EmployeeRecord(**user_data)
    # Use validated record
except ValidationError as e:
    # Handle validation errors
    print(e.errors())
```

### Initialize Database
```python
from db.engine import init_db

# On app startup:
await init_db()  # Creates engine and tables
```

---

## Error Handling

### Database Errors
```python
async with get_db_session() as session:
    try:
        result = await session.execute(stmt)
    except SQLAlchemyError as e:
        # Automatic rollback in context manager
        logger.error("database_error", error=str(e))
        raise
```

### Validation Errors
```python
from pydantic import ValidationError

try:
    record = EmployeeRecord(**data)
except ValidationError as e:
    # e.errors() returns list of error dicts
    return {"error": "validation_failed", "details": e.errors()}
```

### Configuration Errors
```python
from pydantic_settings import SettingsConfigDictError

try:
    settings = Settings()
except SettingsConfigDictError as e:
    logger.error("settings_error", error=str(e))
    raise
```

---

## Performance Considerations

### Connection Pooling
- **SQLite**: NullPool (no pooling, new connection per query)
- **PostgreSQL**: 10 connections + 20 overflow (configurable)

### Query Optimization
- Use indexed columns (name, department, office_location)
- Use lazy loading for relationships
- Batch operations when possible

### Session Management
- Always use context managers for automatic cleanup
- Disable autoflush for better control
- Disable expire_on_commit to keep objects valid after commit

---

## Testing Strategy

1. **Unit Tests**: Test individual models and schemas
2. **Integration Tests**: Test database layer with in-memory DB
3. **Validation Tests**: Test Pydantic strict mode
4. **Seeding Tests**: Test 500-row seeding consistency

All tests use pytest-asyncio with asyncio_mode="auto".

---

## Deployment Checklist

- [ ] Copy .env.template to .env
- [ ] Populate .env with production API keys
- [ ] For PostgreSQL: update EMPLOYEE_DB_URL
- [ ] Run poetry install
- [ ] Run pytest tests/ to verify
- [ ] Run python -m data.seed_employees
- [ ] Verify seed output (500 employees)
- [ ] Deploy application
- [ ] Monitor logs via structlog

---

## Additional Resources

- See QUICK_START.md for setup instructions
- See PROJECT_SUMMARY.md for architecture details
- See FILE_MANIFEST.txt for file listing
- Check .env.template for all configuration options
