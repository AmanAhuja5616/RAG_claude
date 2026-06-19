# HANDOFF.md — Multi-Agent RAG System
## OpenAI Agents SDK · Tavily · SQLAlchemy · Claude-primary / OpenAI-fallback
### Version 1.0 | Batch 0 Complete

> Zero-tolerance for hallucination. Every SDK primitive named here is a real,
> documented feature of the OpenAI Agents SDK.

---

## TABLE OF CONTENTS

1. System Vision
2. Technology Stack
3. Agent Roster & Role Matrix (7 agents + 1 critic)
4. Data Architecture
5. Agent–Tool Transformation Map
6. Orchestration Flow (startup + query + revision)
7. SDK Primitives Used (compliance checklist)
8. Persistent Memory Design
9. Guardrails & Validation
10. Human-in-the-Loop Design
11. Batch Plan (7 batches, each with a confirmation gate)
12. Folder / File Structure
13. Environment Variables
14. Dependency Manifest
15. Implementation Notes per Batch

---

## 1. SYSTEM VISION

A production-ready conversational RAG system answering natural-language
questions from two live data sources:

| Source | Content | Stack |
|--------|---------|-------|
| Live Web | News + Weather (location-aware) | Tavily API → chunk → embed → ChromaDB |
| Employee DB | 500-row HR table | SQLAlchemy (SQLite dev / Postgres prod) |

Flagship capability: User asks "What is the weather like where Raghav works?"
→ system resolves Raghav's office_location from SQL, retrieves matching
weather vector from ChromaDB, validates for hallucinations, returns a cited,
grounded answer.

---

## 2. TECHNOLOGY STACK

| Layer | Library / Service | Role |
|-------|------------------|------|
| Agent Orchestration | openai-agents (>=0.0.19) | ALL agent primitives |
| Primary LLM | claude-3-5-sonnet-20241022 via LiteLLM | Claude as default |
| Fallback LLM | gpt-4o (OpenAI) | Fallback on errors/rate-limits |
| Web Search | tavily-python (TavilyClient) | News + weather |
| Embeddings | openai text-embedding-3-small | Vectorise content |
| Vector Store | chromadb (local persistent) | RAG retrieval |
| Relational DB | sqlalchemy + aiosqlite | Employee data |
| Session Memory | SQLiteSession (SDK built-in) | Conversation persistence |
| Tracing | SDK trace() / agent_span() / function_span() | Observability |
| Validation | Pydantic v2 | Structured outputs |
| Model Routing | MultiProvider + LiteLLMProvider via RunConfig | Claude <-> OpenAI |

---

## 3. AGENT ROSTER & ROLE MATRIX

### 3.1 — 7 Agents (all named contextually)

```
NEXUS  (Orchestrator)
  Model:    litellm/anthropic/claude-3-5-sonnet-20241022 (primary)
            gpt-4o (fallback)
  Role:     Receives all user NLP queries. Decides routing. Merges
            answers. Hands off to ValidatorSentinel before reply.
  Tools:    [DataPilot.as_tool(), WebSentinel.as_tool(),
             MemoryLedger.as_tool(), TavilyHarvester.as_tool()]
  Handoffs: -> ValidatorSentinel

DataPilot  (SQL Intelligence Agent)  ->  becomes TOOL for NEXUS
  Model:    litellm/anthropic/claude-3-5-sonnet-20241022
  Role:     NLP -> parameterised SQL -> async SQLAlchemy query
  Tools:    [sql_query_tool, schema_inspector_tool]
  Output:   EmployeeQueryResult (Pydantic)
  SDK:      DataPilot.as_tool(tool_name="employee_data_lookup")

WebSentinel  (RAG Retrieval Agent)  ->  becomes TOOL for NEXUS
  Model:    litellm/anthropic/claude-3-5-sonnet-20241022
  Role:     Query ChromaDB; trigger live Tavily refresh if stale
  Tools:    [vector_search_tool, tavily_search_tool, embed_and_store_tool]
  Output:   RAGRetrievalResult (Pydantic)
  SDK:      WebSentinel.as_tool(tool_name="news_weather_lookup")

MemoryLedger  (Context Agent)  ->  becomes TOOL for NEXUS
  Model:    gpt-4o-mini  (lightweight, cost-efficient)
  Role:     Read/write SQLiteSession; track user prefs + past queries
  Tools:    [session_read_tool, session_write_tool]
  SDK:      MemoryLedger.as_tool(tool_name="memory_context")

TavilyHarvester  (Ingestion Agent)
  Model:    gpt-4o-mini
  Role:     Fetch news+weather, chunk, embed, upsert to ChromaDB.
            Runs at startup + on-demand when WebSentinel detects stale data.
  Tools:    [tavily_search_tool, embed_and_store_tool, location_mapper_tool]
  SDK:      Also exposed as TavilyHarvester.as_tool(tool_name="live_refresh")
            when NEXUS needs on-demand re-ingestion

ValidatorSentinel  (Critic Agent)  <-  HANDOFF TARGET from NEXUS
  Model:    gpt-4o  (reliable, structured critique)
  Role:     Receives NEXUS draft answer. Scores groundedness.
            If score < 0.80 -> verdict=REVISE -> back to NEXUS.
            If score >= 0.80 -> verdict=PASS -> answer delivered.
            After 2 REVISE loops -> verdict=REJECT -> HumanGate.
  Output:   ValidationReport (Pydantic, see Section 3.2)
  SDK:      Receives via handoff(ValidatorSentinel, on_handoff=callback)

HumanGate  (Approval Interrupt)
  Not an LLM agent — a structured approval wrapper.
  SDK:      needs_approval=StaticApprovalPolicy on sensitive DataPilot.as_tool
            Resume via: await run_state.approve(tool_call_id)
                        await run_state.reject(tool_call_id, reason=...)
  Triggers: salary queries, 2x REVISE from ValidatorSentinel,
            output guardrail tripwire, user types "escalate to human"
```

### 3.2 — Critic Schema (ValidatorSentinel output_type)

```python
class ValidationReport(BaseModel):
    groundedness_score: float          # 0.0-1.0; must be >= 0.80 to PASS
    hallucination_flags: list[str]     # specific ungrounded claims
    source_citations: list[str]        # sources used to verify
    verdict: Literal["PASS","REVISE","REJECT"]
    revision_guidance: str | None      # populated when verdict != PASS
```

---

## 4. DATA ARCHITECTURE

### 4.1 — SQLAlchemy Employee Table (500 rows)

```python
class Employee(Base):
    __tablename__ = "employees"
    employee_id     = Column(String(10), primary_key=True)   # "EMP001"-"EMP500"
    name            = Column(String(100), nullable=False)
    age             = Column(Integer, nullable=False)          # 22-65
    department      = Column(String(50), nullable=False)
    office_location = Column(String(100), nullable=False)      # <- maps to weather
    email           = Column(String(120), nullable=False, unique=True)
    salary          = Column(Integer, nullable=False)
    hire_date       = Column(DateTime, nullable=False)

15 canonical office_location values:
"New York, USA" | "London, UK" | "San Francisco, USA" | "Berlin, Germany"
"Tokyo, Japan"  | "Sydney, Australia" | "Toronto, Canada" | "Mumbai, India"
"Singapore"     | "Paris, France"     | "Dubai, UAE"      | "Sao Paulo, Brazil"
"Chicago, USA"  | "Seattle, USA"      | "Austin, USA"
```

### 4.2 — ChromaDB Vector Schema

```
Collection: "rag_knowledge"
Per document:
  id:              UUID (deterministic: hash(url + location))
  document:        chunked text <= 512 tokens
  embedding:       float[1536]  (text-embedding-3-small)
  metadata:
    source_type:    "news" | "weather"
    location:       "Mumbai, India"   <- MUST match Employee.office_location
    headline:       "..."
    published_at:   ISO 8601
    url:            "https://..."
    freshness_hours: int
```

### 4.3 — Semantic Location Mapping

```
location_mapper_tool(raw_location: str) -> canonical: str
Uses an LLM call (gpt-4o-mini) with structured Pydantic output.
Results are cached in a module-level dict for the process lifetime.
Examples:
  "NYC, New York"       -> "New York, USA"
  "Greater London"      -> "London, UK"
  "Northern California" -> "San Francisco, USA"
```

---

## 5. AGENT-TOOL TRANSFORMATION MAP

### 5.1 — Agent -> Tool (agent.as_tool())

| Agent | Tool Name | Owner |
|-------|-----------|-------|
| DataPilot | employee_data_lookup | NEXUS |
| WebSentinel | news_weather_lookup | NEXUS |
| MemoryLedger | memory_context | NEXUS |
| TavilyHarvester | live_refresh | NEXUS (on-demand) |

```python
nexus_agent = Agent(
    name="NEXUS",
    model="litellm/anthropic/claude-3-5-sonnet-20241022",
    tools=[
        data_pilot.as_tool(
            tool_name="employee_data_lookup",
            tool_description="Query employee DB. Use for name, age, department, office_location.",
            max_turns=5,
        ),
        web_sentinel.as_tool(
            tool_name="news_weather_lookup",
            tool_description="Retrieve news or weather. Always pass a location string.",
            max_turns=5,
        ),
        memory_ledger.as_tool(
            tool_name="memory_context",
            tool_description="Load or save session context and user preferences.",
            max_turns=3,
        ),
    ],
    handoffs=[handoff(validator_sentinel, on_handoff=log_handoff_event)],
)
```

### 5.2 — Tool -> Agent Escalation

When sql_query_tool cannot resolve an ambiguous query, it returns
{ "escalate": true, "reason": "..." }. DataPilot's tool_use_behavior
is a ToolsToFinalOutputFunction that detects this flag and allows the
LLM to trigger a handoff or re-query with schema_inspector_tool first.

### 5.3 — Handoff Graph

```
User Query
    |
    v
NEXUS (orchestrator) --tool--> DataPilot
                     --tool--> WebSentinel
                     --tool--> MemoryLedger
                     --handoff--> ValidatorSentinel
                                      |
                                      +- PASS ---------> Final answer
                                      +- REVISE -------> NEXUS (max 2 loops)
                                      +- REJECT -------> HumanGate (approval)
```

---

## 6. ORCHESTRATION FLOW

### 6.1 — Startup Phase

```
1. TavilyHarvester.run():
   a. For each of 15 locations:
      -> AsyncTavilyClient.search(f"weather {location}") -> results
      -> location_mapper_tool(raw_location) -> canonical
      -> chunk_text(content, max_tokens=400, overlap=50)
      -> openai.embeddings.create(text, model="text-embedding-3-small")
      -> chromadb.upsert(id, embedding, document, metadata)
   b. AsyncTavilyClient.search("latest news", max_results=10)
      -> same pipeline as above, source_type="news"
2. SQLAlchemy: seed_employees.py creates 500 Employee rows
3. SQLiteSession("startup", "data/sessions.db") initialised
```

### 6.2 — Per-Turn Query Phase

```
User: "What's the weather like where Raghav works?"

NEXUS Turn 1:
  +- Calls memory_context -> loads prior session (empty on first turn)
  +- Calls employee_data_lookup("Raghav")
  |    DataPilot: SELECT * FROM employees WHERE name ILIKE '%Raghav%'
  |    -> {name:"Raghav Sharma", office_location:"Mumbai, India", ...}
  +- Calls news_weather_lookup("Mumbai, India weather")
  |    WebSentinel: chroma.query(embedding, where={"location":"Mumbai, India"})
  |    -> top 3 chunks: {weather:"32C, humid", published_at:"...", url:"..."}
  +- NEXUS synthesises draft answer

NEXUS -> handoff -> ValidatorSentinel:
  +- Is Raghav in DB? YES
  +- Is weather cited from vector store? YES
  +- Any fabricated claims? NONE
  +- groundedness_score: 0.94 -> verdict: PASS
  +- Final answer returned to user
```

### 6.3 — Revision Loop

```
ValidatorSentinel: verdict=REVISE, guidance="Weather data is 8h old, stale"
    |
    v
NEXUS re-runs with revision_guidance injected into new turn:
    +- Calls live_refresh(location="Mumbai, India")
         TavilyHarvester (as_tool): fresh fetch -> embed -> upsert
    +- Calls news_weather_lookup again -> fresh vectors retrieved
    +- New draft -> handoff -> ValidatorSentinel -> PASS
```

---

## 7. SDK PRIMITIVES USED  (compliance checklist)

EVERY item below is a real, documented SDK feature.

```
Agent(name, instructions, model, tools, handoffs, output_type)
Runner.run() / Runner.run_sync()
agent.as_tool(tool_name, tool_description, max_turns, needs_approval)
handoff(agent, on_handoff=callback)
@function_tool  /  FunctionTool(fn, strict_json_schema=True)
RunContextWrapper[T]  (custom AppContext dataclass)
RunConfig(model_provider, call_model_input_filter, handoff_input_filter)
MultiProvider()  ->  auto-routes "litellm/*" to LiteLLMProvider
SQLiteSession(session_id, db_path)
@input_guardrail  /  @output_guardrail
GuardrailFunctionOutput(output_info, tripwire_triggered)
InputGuardrailTripwireTriggered  /  OutputGuardrailTripwireTriggered
trace(name, metadata)  context manager
agent_span() / function_span() / guardrail_span() / handoff_span()
RunHooks: on_agent_start, on_agent_end, on_tool_end, on_handoff
output_type=PydanticModel  on structured agents
tool_use_behavior=ToolsToFinalOutputFunction  on DataPilot
RunConfig.call_model_input_filter  (token trimming)
RunConfig.handoff_input_filter  (clean context on handoff)
needs_approval=StaticApprovalPolicy  (HumanGate)
await run_state.approve() / run_state.reject()
```

---

## 8. PERSISTENT MEMORY DESIGN

```python
# Session layer (per user)
session = SQLiteSession(
    session_id=f"user_{user_id}",
    db_path="data/sessions.db"     # persists across restarts
)
result = await Runner.run(nexus_agent, user_input,
                           context=app_context, session=session)
# SDK auto-prepends history before each turn, auto-appends after

# Application context (injected into every tool via RunContextWrapper)
@dataclass
class AppContext:
    user_id: str
    session_id: str
    db_engine: AsyncEngine
    chroma_client: ChromaClient
    chroma_collection: Collection
    model_fallback_count: int       # tracks Claude->OpenAI switches
    current_query_metadata: dict
```

| Layer | Storage | Scope | TTL |
|-------|---------|-------|-----|
| Conversation history | SQLiteSession file | Per user | Indefinite |
| Vector knowledge | ChromaDB persistent | Global | 6h weather |
| Employee data | SQLAlchemy SQLite | Global | Static |
| App context | In-memory dataclass | Request | Request |
| Traces | SDK trace backend | Global | 7 days |

---

## 9. GUARDRAILS & VALIDATION

```python
# Input guardrail on NEXUS
@input_guardrail
async def pii_and_injection_guardrail(ctx, agent, input):
    # lightweight gpt-4o-mini agent checks for:
    # - prompt injection patterns
    # - social engineering
    # - SQL injection in natural language
    return GuardrailFunctionOutput(
        output_info=result,
        tripwire_triggered=result.is_unsafe
    )

# Output guardrail on NEXUS
@output_guardrail
async def data_leakage_guardrail(ctx, agent, output):
    # blocks: exact salary figures, employee emails, confidential flags
    return GuardrailFunctionOutput(
        output_info=result,
        tripwire_triggered=result.contains_pii
    )
```

Critic loop = ValidatorSentinel (Section 3.2)
groundedness_score < 0.80 -> REVISE (max 2 loops) -> REJECT -> HumanGate

---

## 10. HUMAN-IN-THE-LOOP DESIGN

Trigger conditions:
1. Query touches salary/compensation for a named employee
2. ValidatorSentinel returns REJECT (after 2x REVISE)
3. Output guardrail tripwire fires
4. User explicitly says "escalate to human"

```python
sensitive_data_pilot = data_pilot.as_tool(
    tool_name="sensitive_employee_lookup",
    needs_approval=StaticApprovalPolicy(approved=False),
)

async def handle_approval(run_state, decision: str):
    if decision.strip().lower() in ("y", "yes", "approve"):
        return await run_state.approve(tool_call_id)
    return await run_state.reject(tool_call_id, reason=decision)
```

---

## 11. BATCH PLAN (7 BATCHES WITH CONFIRMATION GATES)

### BATCH 1 — Foundation & Data Layer
Files: pyproject.toml, .env.template, config/settings.py, models/employee.py,
       models/schemas.py, db/engine.py, db/session_factory.py,
       data/seed_employees.py, tests/test_db_seed.py
STATUS: COMPLETE ✅

### BATCH 2 — Tools Layer
Files: tools/sql_tools.py, tools/vector_tools.py,
       tools/tavily_tools.py, tools/session_tools.py
-> CONFIRMATION GATE 2

### BATCH 3 — Agent Definitions
Files: agents/context.py, agents/nexus.py, agents/data_pilot.py,
       agents/web_sentinel.py, agents/memory_ledger.py,
       agents/tavily_harvester.py, agents/validator_sentinel.py,
       agents/human_gate.py, agents/prompts/*.txt
-> CONFIRMATION GATE 3

### BATCH 4 — Guardrails, Hooks & Tracing
Files: guardrails/input_guardrails.py, guardrails/output_guardrails.py,
       hooks/run_hooks.py, tracing/trace_config.py
-> CONFIRMATION GATE 4

### BATCH 5 — Ingestion Pipeline & RAG Engine
Files: ingestion/harvester_runner.py, ingestion/chunker.py,
       rag/chroma_store.py, rag/retriever.py, scripts/ingest_now.py
-> CONFIRMATION GATE 5

### BATCH 6 — Orchestration Runner & Conversation CLI
Files: runner/app_runner.py, runner/fallback_handler.py,
       runner/revision_loop.py, cli/chat.py, main.py
-> CONFIRMATION GATE 6

### BATCH 7 — Tests, Hardening & Production Readiness
Files: tests/test_tools.py, tests/test_agents.py, tests/test_e2e.py,
       tests/test_guardrails.py, tests/test_fallback.py, docker-compose.yml
-> CONFIRMATION GATE 7 - DONE

---

## 12. FOLDER / FILE STRUCTURE

```
multi-agent-rag/
├── .env.template
├── .env                         (gitignored)
├── pyproject.toml
├── main.py
├── config/
│   ├── __init__.py
│   └── settings.py
├── models/
│   ├── __init__.py
│   ├── employee.py
│   └── schemas.py
├── db/
│   ├── __init__.py
│   ├── engine.py
│   └── session_factory.py
├── data/
│   ├── __init__.py
│   ├── seed_employees.py
│   ├── sessions.db              (gitignored)
│   └── chroma/                  (gitignored, auto-created)
├── agents/
│   ├── context.py
│   ├── nexus.py
│   ├── data_pilot.py
│   ├── web_sentinel.py
│   ├── memory_ledger.py
│   ├── tavily_harvester.py
│   ├── validator_sentinel.py
│   ├── human_gate.py
│   └── prompts/
│       ├── nexus_system.txt
│       ├── data_pilot_system.txt
│       ├── web_sentinel_system.txt
│       ├── validator_sentinel_system.txt
│       └── tavily_harvester_system.txt
├── tools/
│   ├── sql_tools.py
│   ├── vector_tools.py
│   ├── tavily_tools.py
│   └── session_tools.py
├── guardrails/
│   ├── input_guardrails.py
│   └── output_guardrails.py
├── hooks/
│   └── run_hooks.py
├── tracing/
│   └── trace_config.py
├── ingestion/
│   ├── harvester_runner.py
│   └── chunker.py
├── rag/
│   ├── chroma_store.py
│   └── retriever.py
├── runner/
│   ├── app_runner.py
│   ├── fallback_handler.py
│   └── revision_loop.py
├── cli/
│   └── chat.py
├── scripts/
│   └── ingest_now.py
└── tests/
    ├── test_tools.py
    ├── test_agents.py
    ├── test_e2e.py
    ├── test_guardrails.py
    └── test_fallback.py
```

---

## 13. ENVIRONMENT VARIABLES

```bash
ANTHROPIC_API_KEY=sk-ant-...
OPENAI_API_KEY=sk-...
LITELLM_LOG=INFO
TAVILY_API_KEY=tvly-...
SQLITE_DB_PATH=data/sessions.db
CHROMA_PERSIST_PATH=data/chroma
EMPLOYEE_DB_URL=sqlite+aiosqlite:///data/employees.db
PRIMARY_MODEL=litellm/anthropic/claude-3-5-sonnet-20241022
FALLBACK_MODEL=gpt-4o
LIGHTWEIGHT_MODEL=gpt-4o-mini
VALIDATOR_PASS_THRESHOLD=0.80
MAX_REVISION_LOOPS=2
HUMAN_GATE_ENABLED=true
WEATHER_REFRESH_HOURS=6
NEWS_REFRESH_HOURS=12
TAVILY_MAX_RESULTS=10
LOG_LEVEL=INFO
```

---

## 14. DEPENDENCY MANIFEST

```toml
openai-agents = ">=0.0.19"
openai = "^1.40"
litellm = "^1.44"
anthropic = "^0.34"
tavily-python = "^0.5"
chromadb = "^0.5"
sqlalchemy = "^2.0"
aiosqlite = "^0.20"
asyncpg = "^0.29"
pydantic = "^2.8"
pydantic-settings = "^2.3"
python-dotenv = "^1.0"
faker = "^26"
rich = "^13"
structlog = "^24"
tenacity = "^8.3"
pytest = "^8"
pytest-asyncio = "^0.23"
pytest-cov = "^5"
respx = "^0.21"
```

---

## 15. IMPLEMENTATION NOTES PER BATCH

### Batch 1
- Faker seed=42 for reproducibility
- model_config = ConfigDict(strict=True) on all Pydantic schemas
- create_async_engine() always — never sync in async context

### Batch 2
- sql_query_tool: SELECT-only allowlist check before execution
- sql_query_tool: parameterised queries only, never f-strings in SQL
- location_mapper_tool: module-level dict cache for LLM calls
- All tools: strict_json_schema=True

### Batch 3
- NEXUS prompt: "Cite source of every factual claim"
- DataPilot prompt: "NEVER guess. Call schema_inspector_tool if uncertain"
- ValidatorSentinel prompt: "Score < 0.80 means REVISE. Zero tolerance."
- Claude model string: "litellm/anthropic/claude-3-5-sonnet-20241022"
- Fallback: catch openai.APIError or anthropic.APIStatusError -> "gpt-4o"

### Batch 4
- Guardrail micro-agents use gpt-4o-mini for cost efficiency
- trace() name pattern: "nexus_query:{user_id}:{query_hash}"

### Batch 5
- Chromadb ID: deterministic = sha256(url + canonical_location)[:32]
- Chunker: 512 char max, 50 char overlap

### Batch 6
- Revision loop: for attempt in range(MAX_REVISION_LOOPS) — not recursive
- Fallback: try/except -> swap RunConfig.model -> increment fallback_count

### Batch 7
- Mocks: respx for Tavily, openai test client for embeddings
- Test DB: 10-row fixture including "Raghav Sharma" in "Mumbai, India"

---

## DOCUMENTATION SOURCES

- https://openai.github.io/openai-agents-python/agents/
- https://openai.github.io/openai-agents-python/handoffs/
- https://openai.github.io/openai-agents-python/tools/
- https://openai.github.io/openai-agents-python/multi_agent/
- https://openai.github.io/openai-agents-python/sessions/
- https://openai.github.io/openai-agents-python/guardrails/
- https://openai.github.io/openai-agents-python/models/
- https://openai.github.io/openai-agents-python/tracing/
- https://openai.github.io/openai-agents-python/running_agents/
- https://openai.github.io/openai-agents-python/context/
- https://docs.tavily.com/sdk/python/reference
- https://blog.tavily.com/hybrid-rag-with-tavily-combining-static-knowledge-and-dynamic-web-data/

---
End of HANDOFF.md | Updated after Batch 1
