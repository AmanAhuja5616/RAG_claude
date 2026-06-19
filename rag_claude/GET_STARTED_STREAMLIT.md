# 🚀 Get Started with Streamlit App

Complete step-by-step guide to run the Multi-Agent RAG System with Streamlit.

---

## Prerequisites

- Python 3.11+
- API Keys for:
  - [Anthropic Claude API](https://console.anthropic.com/) - ANTHROPIC_API_KEY
  - [OpenAI API](https://platform.openai.com/) - OPENAI_API_KEY
  - [Tavily Search API](https://tavily.com/) - TAVILY_API_KEY

---

## Option 1: Use the Launch Script (Fastest)

### On macOS/Linux:
```bash
cd /path/to/rag_claude
chmod +x run_streamlit.sh
./run_streamlit.sh
```

### On Windows:
```cmd
cd C:\path\to\rag_claude
run_streamlit.bat
```

This script will:
1. ✓ Create `.env` from template
2. ✓ Install dependencies (if needed)
3. ✓ Seed the database
4. ✓ Launch the Streamlit app

**Done!** Open your browser to `http://localhost:8501`

---

## Option 2: Manual Setup

### Step 1: Install Dependencies

Using Poetry (recommended):
```bash
cd /path/to/rag_claude
poetry install
```

Or with pip:
```bash
pip install streamlit>=1.40 anthropic openai litellm chromadb sqlalchemy
```

### Step 2: Add API Keys

```bash
cp .env.template .env
```

Edit `.env` and add your API keys:
```env
ANTHROPIC_API_KEY=sk-ant-your-key-here
OPENAI_API_KEY=sk-your-key-here
TAVILY_API_KEY=tvly-your-key-here
```

**Tip:** Don't have keys? Get them from:
- [Anthropic Console](https://console.anthropic.com/)
- [OpenAI Platform](https://platform.openai.com/)
- [Tavily API](https://tavily.com/)

### Step 3: Seed the Database

```bash
python -m data.seed_employees
```

This creates 500 employees across 7 departments and 15 office locations.

### Step 4: Launch the App

```bash
streamlit run streamlit_app.py
```

Your browser should open automatically to `http://localhost:8501`.

If not, manually navigate to: **http://localhost:8501**

---

## First Run Walkthrough

When you first launch the app, here's what happens:

```
🤖 System initializing...
    ↓ Setting up database
    ↓ Connecting to ChromaDB
    ↓ Building agent pipeline
    ↓ Ready! ✓
```

**First query might take 30-60 seconds** because it ingests data from Tavily into ChromaDB. Subsequent queries are faster (5-15 seconds).

---

## Using the App

### 💬 Chat Interface

Type your question in the chat box:
- "What's the weather like where Raghav works?"
- "How many engineers do we have?"
- "Show me department salary stats"

### 📊 Sidebar Controls

**Settings:**
- Change User ID for separate sessions
- View active models

**Knowledge Base:**
- View document statistics
- Trigger data ingestion

**Quick Actions:**
- Clear history
- View example queries

### 📋 Results Display

Each answer shows:
- **Verdict**: ✓ PASS, ⚠ REVISE, ✗ REJECT
- **Groundedness Score**: 0-100%
- **Grounding Sources**: What data supports the answer
- **Validation Details**: Expandable section

---

## Example Queries to Try

Copy and paste these into the chat:

1. **Employee Database**
   - "How many employees work in Engineering?"
   - "Who works in the Tokyo office?"
   - "Show me the highest-paid departments"

2. **Weather Intelligence**
   - "What's the weather where Raghav works?"
   - "Is it raining anywhere in Europe?"
   - "What's the temperature in New York?"

3. **Follow-ups (Uses Memory)**
   - "How many are in that department?"
   - "What's the average salary there?"
   - "Where do they work?"

---

## Troubleshooting

### "Port 8501 is already in use"
Run on a different port:
```bash
streamlit run streamlit_app.py --server.port 8502
```

### "ModuleNotFoundError: No module named 'config'"
Make sure you're running from the project root:
```bash
cd /path/to/rag_claude  # ← Important!
streamlit run streamlit_app.py
```

### "Failed to initialize system"
Check your `.env` file:
```bash
cat .env | grep -E "ANTHROPIC_API_KEY|OPENAI_API_KEY|TAVILY_API_KEY"
```

If empty, add your keys.

### "Connection refused: ChromaDB"
The `data/` directory should have been created. If not:
```bash
mkdir -p data
python -m data.seed_employees
streamlit run streamlit_app.py
```

### "Query takes 60+ seconds"
This is normally the **first query** ingesting data. Subsequent queries should be 5-15 seconds.

Check that your API keys are valid:
- Test with: `python -c "from config.settings import settings; print(settings.primary_model)"`

---

## File Structure

What was created:
```
rag_claude/
├── streamlit_app.py              ← Main app (what you just launched)
├── .streamlit/
│   └── config.toml              ← Streamlit theme config
├── run_streamlit.sh             ← macOS/Linux launcher
├── run_streamlit.bat            ← Windows launcher
├── GET_STARTED_STREAMLIT.md     ← This file
├── STREAMLIT_SETUP.md           ← Full documentation
└── ... (existing project files)
```

---

## Next Steps

### Want to customize?

Edit `streamlit_app.py`:
- Change colors in `.streamlit/config.toml`
- Add new cards/sections in `render_*` functions
- Modify example queries list

### Want to deploy?

See **STREAMLIT_SETUP.md** Production Deployment section.

### Want to integrate with your app?

The Streamlit app wraps `runner/app_runner.py`, which is the core RAG engine. You can:
- Use `AppRunner` in other UIs (FastAPI, React, etc.)
- Import individual agents for custom workflows
- Extend with additional tools

---

## Commands Reference

```bash
# Run the app
streamlit run streamlit_app.py

# Run on custom port
streamlit run streamlit_app.py --server.port 8502

# Run with debug logging
LOGLEVEL=DEBUG streamlit run streamlit_app.py

# Run headless (no browser)
streamlit run streamlit_app.py --server.headless true

# Kill the app
Ctrl+C

# View logs
streamlit run streamlit_app.py 2>&1 | grep -i "error"

# Reset Streamlit cache
streamlit cache clear

# Delete database and restart
rm data/employees.db data/chroma -rf
python -m data.seed_employees
streamlit run streamlit_app.py
```

---

## Architecture Diagram

```
┌─────────────────────────────────────┐
│   Streamlit Web UI                  │
│  (streamlit_app.py)                 │
├─────────────────────────────────────┤
│   Chat Interface                    │
│   • Message Display                 │
│   • Input Box                       │
│   • Sidebar Controls                │
├─────────────────────────────────────┤
│   AppRunner (Singleton)             │
│   • Manages DB Engine               │
│   • Manages ChromaDB                │
│   • Builds Agent Pipeline           │
├─────────────────────────────────────┤
│   Agent Pipeline                    │
│   • NEXUS (Orchestrator)            │
│   • Data Pilot (Employees)          │
│   • Web Sentinels (External Data)   │
│   • Validator Sentinel              │
├─────────────────────────────────────┤
│   Data Layer                        │
│   • SQLAlchemy (Async)              │
│   • SQLite/PostgreSQL               │
│   • ChromaDB (Vectors)              │
└─────────────────────────────────────┘
```

---

## FAQ

**Q: Can I use my own database?**  
A: Yes, edit `.env` and set `EMPLOYEE_DB_URL` to your PostgreSQL connection string.

**Q: Can I run multiple users?**  
A: Streamlit is single-user. For multi-user, use FastAPI wrapper (see `main.py`).

**Q: How do I persist conversations?**  
A: They're automatically saved in the SQLite session database.

**Q: Can I use different LLM models?**  
A: Yes, edit `PRIMARY_MODEL` in `.env`.

**Q: How long is ingestion?**  
A: First query: 30-60s (one-time). Subsequent: 5-15s.

**Q: Is my data secure?**  
A: Yes, it stays local unless you query external APIs (Tavily, Claude, etc.).

---

## Getting Help

- **Errors?** Check the Streamlit console (terminal) for detailed logs
- **Documentation:** See `STREAMLIT_SETUP.md`
- **Code Issues:** Check `PROJECT_SUMMARY.md`, `QUICK_START.md`, `CODE_REFERENCE.md`
- **Architecture:** See `CLAUDE_ARCHITECTURE_TOPICS.md`

---

**Happy querying! 🎉**
