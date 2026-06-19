# Streamlit Application Setup

Interactive web UI for the Multi-Agent RAG System.

## Quick Start

### 1. Install Streamlit

```bash
poetry install
```

(Or manually: `pip install streamlit>=1.40`)

### 2. Configure Environment

```bash
cp .env.template .env
# Edit .env with your API keys:
# - ANTHROPIC_API_KEY
# - OPENAI_API_KEY
# - TAVILY_API_KEY
```

### 3. Seed Database (First Time Only)

```bash
python -m data.seed_employees
```

### 4. Run the App

```bash
streamlit run streamlit_app.py
```

The app will open at: `http://localhost:8501`

---

## Features

### 💬 Interactive Chat
- Multi-turn conversation with memory
- Real-time agent responses
- Query and answer display

### 📊 Validation Reports
- Groundedness score display
- Hallucination detection alerts
- Grounding sources
- Model fallback indication

### 📈 Knowledge Base Management
- View ChromaDB statistics
- Trigger ingestion pipeline
- Monitor document count

### ⚙️ System Configuration
- User ID selection
- Model display (Primary/Fallback)
- Validation thresholds
- System information

### 🎯 Quick Actions
- Clear conversation history
- Example query suggestions
- Sidebar settings panel

---

## How It Works

```
User Input (Chat Box)
    ↓
Query sent to AppRunner
    ↓
Multi-Agent Pipeline
  • NEXUS coordinates
  • Data Pilot queries employees
  • Web Sentinels fetch external data
  • Validator Sentinel checks groundedness
    ↓
Result returned with validation report
    ↓
Display answer + metadata in chat
```

---

## Example Queries

- "What's the weather like where Raghav works?"
- "How many employees work in Engineering?"
- "Who works in the Tokyo office?"
- "What's the latest news?"
- "Show me salary statistics by department"

---

## Sidebar Controls

**⚙️ Settings**
- Change User ID for separate sessions
- View active model configuration

**📊 Knowledge Base**
- View ChromaDB statistics
- Trigger data ingestion

**Quick Actions**
- Clear chat history
- Show/hide example queries

---

## Troubleshooting

### "ModuleNotFoundError: No module named 'config'"
```bash
# Run from project root:
cd /path/to/rag_claude
streamlit run streamlit_app.py
```

### "Failed to initialize system"
Check that:
- `.env` file exists with valid API keys
- Database hasn't been corrupted
- ChromaDB path is writable

### Port Already in Use
```bash
streamlit run streamlit_app.py --server.port 8502
```

### Slow Responses
- First query ingests data (can take 30-60s)
- Subsequent queries are faster
- Check TAVILY_API_KEY is valid

---

## Development

### Adding New Features

1. Add async function in the main module
2. Call it with `asyncio.run()`
3. Wrap long operations in `st.spinner()`
4. Use `st.toast()` for success/error feedback

### Session State Example

```python
if "custom_state" not in st.session_state:
    st.session_state.custom_state = default_value

# Later...
st.session_state.custom_state = new_value
```

### Testing Locally

```bash
streamlit run streamlit_app.py --logger.level=debug
```

---

## Architecture

The Streamlit app wraps the existing `AppRunner` singleton:

```
streamlit_app.py
    ├── Session State (user_id, messages, runner)
    ├── Async Bridge (asyncio.run())
    ├── UI Layout (header, chat, sidebar)
    └── AppRunner (existing RAG system)
        ├── SQLAlchemy Engine
        ├── ChromaDB Collection
        └── Agent Pipeline
```

All core logic remains in `runner/app_runner.py` — the Streamlit app is just a UI layer.

---

## Performance Notes

- **First load**: ~10-15s (system initialization)
- **First query**: ~30-60s (ChromaDB ingestion if empty)
- **Subsequent queries**: ~5-15s (depending on complexity)
- **Validation overhead**: +2-5s with validator sentinel

---

## Production Deployment

For production use, consider:

1. **Environment Management**
   - Use secrets management (not .env files)
   - Set `STREAMLIT_SERVER_HEADLESS=true`

2. **Resource Limits**
   - Set `--memory-limit` for container deployments
   - Use `--logger.level=error` to reduce logging overhead

3. **Scale**
   - Streamlit is single-threaded
   - For multiple concurrent users, use FastAPI instead

See `main.py` for FastAPI integration examples.

---

## Logs

Logs are stored using structlog and printed to console:

```bash
# View with filtering
streamlit run streamlit_app.py 2>&1 | grep error
```

Enable debug logging in settings sidebar or:
```bash
LOGLEVEL=DEBUG streamlit run streamlit_app.py
```

---

## Next Steps

- Add export conversation feature
- Add database query UI
- Add custom system prompts
- Add feedback collection
- Performance monitoring dashboard
