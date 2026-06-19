# 🌐 Streamlit Web Application for Multi-Agent RAG System

Complete web UI for the RAG system with interactive chat, validation reports, and knowledge base management.

---

## 📦 What's Included

### Core Application
- **[streamlit_app.py](streamlit_app.py)** — Main web application (13 KB, fully documented)

### Configuration
- **[.streamlit/config.toml](.streamlit/config.toml)** — Theme and styling settings

### Launch Scripts
- **[run_streamlit.sh](run_streamlit.sh)** — macOS/Linux launcher (auto-setup)
- **[run_streamlit.bat](run_streamlit.bat)** — Windows launcher (auto-setup)

### Documentation (Choose Your Path)

| Document | Purpose | Read Time |
|----------|---------|-----------|
| **[GET_STARTED_STREAMLIT.md](GET_STARTED_STREAMLIT.md)** | ⭐ START HERE - Step-by-step setup | 5-10 min |
| **[INSTALLATION_CHECKLIST.md](INSTALLATION_CHECKLIST.md)** | Verification checklist | 3-5 min |
| **[STREAMLIT_FEATURES.md](STREAMLIT_FEATURES.md)** | Visual feature showcase | 5 min |
| **[STREAMLIT_SETUP.md](STREAMLIT_SETUP.md)** | Full technical docs | 10 min |

---

## 🚀 Quick Start (3 Steps)

### Step 1: Run Launcher (handles everything)

**macOS/Linux:**
```bash
cd /path/to/rag_claude
chmod +x run_streamlit.sh
./run_streamlit.sh
```

**Windows:**
```cmd
cd C:\path\to\rag_claude
run_streamlit.bat
```

### Step 2: Add API Keys
When prompted, edit `.env` and add:
- `ANTHROPIC_API_KEY` from [https://console.anthropic.com/](https://console.anthropic.com/)
- `OPENAI_API_KEY` from [https://platform.openai.com/](https://platform.openai.com/)
- `TAVILY_API_KEY` from [https://tavily.com/](https://tavily.com/)

### Step 3: Open Browser
Navigate to: **http://localhost:8501**

---

## ✨ Features

### 💬 Interactive Chat
- Multi-turn conversation memory
- Message history
- Auto-scroll to latest message

### 📊 Validation Reports
- **Verdict Display**: ✓ PASS, ⚠ REVISE, ✗ REJECT
- **Groundedness Score**: 0-100%
- **Hallucination Detection**: Yes/No
- **Grounding Sources**: Supporting data

### ⚙️ Sidebar Controls
- User ID configuration
- Model names display
- Knowledge base stats
- Ingestion trigger
- Clear history button
- Example queries

### 🎯 Quick Actions
- Refresh ChromaDB statistics
- Trigger data ingestion
- Clear conversation history
- View example queries

---

## 📚 Documentation Guide

### For First-Time Users
👉 Start with **[GET_STARTED_STREAMLIT.md](GET_STARTED_STREAMLIT.md)**
- Covers installation step-by-step
- Troubleshooting section
- Example queries to try
- FAQ

### For Setup Verification  
👉 Use **[INSTALLATION_CHECKLIST.md](INSTALLATION_CHECKLIST.md)**
- Pre-installation checks
- Step-by-step verification
- Success criteria
- Quick fixes

### For Feature Understanding
👉 Read **[STREAMLIT_FEATURES.md](STREAMLIT_FEATURES.md)**
- Visual mockups of UI
- Interaction flows
- Component reference
- Accessibility notes

### For Advanced Usage
👉 See **[STREAMLIT_SETUP.md](STREAMLIT_SETUP.md)**
- Full API reference
- Development guidelines
- Production deployment
- Performance optimization

---

## 🎯 Example Queries to Try

Copy any of these into the chat:

```
• "What's the weather like where Raghav works?"
• "How many employees work in Engineering?"
• "Who works in the Tokyo office?"
• "Show me salary statistics by department"
• "What's the latest news?"
```

---

## 🏗️ Architecture

```
┌─────────────────────────────────────┐
│   Streamlit Web UI                  │
│   streamlit_app.py                  │
└────────────┬────────────────────────┘
             │
             ↓
┌─────────────────────────────────────┐
│   AppRunner (Singleton)             │
│   runner/app_runner.py              │
└────────────┬────────────────────────┘
             │
             ↓
┌─────────────────────────────────────┐
│   Multi-Agent Pipeline              │
│   • NEXUS (Orchestrator)            │
│   • Data Pilot (Employees)          │
│   • Web Sentinels (External Data)   │
│   • Validator Sentinel (Grounding)  │
└────────────┬────────────────────────┘
             │
             ↓
┌─────────────────────────────────────┐
│   Data Layer                        │
│   • SQLAlchemy (Async)              │
│   • SQLite/PostgreSQL               │
│   • ChromaDB (Vectors)              │
└─────────────────────────────────────┘
```

---

## ⏱️ Performance

| Phase | Time | Notes |
|-------|------|-------|
| App startup | 10-15s | System initialization |
| First query | 30-60s | ChromaDB ingestion (one-time) |
| Normal query | 5-15s | Typical response time |
| Validation | +2-5s | Adds to query time |

---

## 🔧 Commands Reference

```bash
# Run app (auto-setup)
./run_streamlit.sh              # Linux/Mac
run_streamlit.bat               # Windows

# Run app (manual)
streamlit run streamlit_app.py

# Custom port (if 8501 is in use)
streamlit run streamlit_app.py --server.port 8502

# Debug mode
LOGLEVEL=DEBUG streamlit run streamlit_app.py

# Headless (no browser)
streamlit run streamlit_app.py --server.headless true

# Clear cache
streamlit cache clear

# Kill app
Ctrl+C
```

---

## 🆘 Troubleshooting

### Port Already in Use
```bash
streamlit run streamlit_app.py --server.port 8502
```

### ModuleNotFoundError
```bash
# Ensure you're in the project root
cd /path/to/rag_claude
streamlit run streamlit_app.py
```

### Missing API Keys
Edit `.env` file and add your keys:
- Don't leave them blank
- Don't use quotes around them

### Slow First Query
This is **normal**! First query ingests data from Tavily (30-60 seconds).
Subsequent queries will be much faster (5-15 seconds).

### Database Issues
```bash
# Delete and recreate
rm -rf data/employees.db data/chroma
python -m data.seed_employees
streamlit run streamlit_app.py
```

**See [GET_STARTED_STREAMLIT.md](GET_STARTED_STREAMLIT.md) for more help.**

---

## 📊 File Structure

```
rag_claude/
├── streamlit_app.py              ← Main web app
├── .streamlit/
│   └── config.toml              ← Theme config
├── run_streamlit.sh             ← Linux/Mac launcher
├── run_streamlit.bat            ← Windows launcher
├── README_STREAMLIT.md          ← This file
├── GET_STARTED_STREAMLIT.md     ← Setup guide
├── INSTALLATION_CHECKLIST.md    ← Verification
├── STREAMLIT_FEATURES.md        ← Feature guide
├── STREAMLIT_SETUP.md           ← Full docs
└── ... (existing project files)
```

---

## 🎓 Learning Path

1. **Quick Start**: Run launcher script (30 seconds)
2. **Setup**: Add API keys (2 minutes)
3. **First Query**: Try example query (1-2 minutes)
4. **Explore**: Click sidebar buttons (5 minutes)
5. **Understand**: Read feature documentation (10 minutes)
6. **Customize**: Edit config.toml for styling (5 minutes)

**Total time to proficiency: ~30 minutes**

---

## ✅ Success Criteria

After launching, verify:
- [ ] Browser opens to http://localhost:8501
- [ ] Page shows "🤖 Multi-Agent RAG System"
- [ ] Sidebar appears with controls
- [ ] Chat input box accepts text
- [ ] At least one query works
- [ ] Validation report appears below answer
- [ ] No Python errors in terminal

---

## 🚢 Deployment

For production deployment, see **[STREAMLIT_SETUP.md](STREAMLIT_SETUP.md)** section on:
- Environment management
- Resource limits
- Multi-user scaling
- Security considerations

---

## 💬 Example Interaction

```
You: "What's the weather where Raghav works?"

🤖: "Based on the employee database, Raghav works in 
    Mumbai, India. According to current weather data,
    it's 32°C and sunny with 60% humidity."

📋 Validation Details
┌─────────────────────────────────────┐
│ 🟢 PASS | Score: 92% | Risk: 8%    │
│                                     │
│ 📚 Grounding Sources:               │
│ • Employee DB: Raghav location      │
│ • Tavily API: Current weather       │
│ • ChromaDB: Pattern matching        │
└─────────────────────────────────────┘

⏱️ 12:35:45 | 🔄 0 revisions
```

---

## 🆘 Need Help?

| Issue | Resource |
|-------|----------|
| How do I get started? | [GET_STARTED_STREAMLIT.md](GET_STARTED_STREAMLIT.md) |
| What features does it have? | [STREAMLIT_FEATURES.md](STREAMLIT_FEATURES.md) |
| How do I verify setup? | [INSTALLATION_CHECKLIST.md](INSTALLATION_CHECKLIST.md) |
| How do I deploy? | [STREAMLIT_SETUP.md](STREAMLIT_SETUP.md) |
| Are there example queries? | See "Example Queries to Try" above |
| Troubleshooting? | See "Troubleshooting" section above |

---

## 🎉 Ready to Launch?

```bash
# macOS/Linux
./run_streamlit.sh

# Windows
run_streamlit.bat

# Manual
streamlit run streamlit_app.py
```

Then open: **http://localhost:8501**

---

## 📝 Notes

- All core RAG logic remains in `runner/app_runner.py` (unchanged)
- Streamlit app is a clean UI layer over existing system
- Session state managed automatically
- Async operations handled seamlessly
- No external dependencies beyond Streamlit

---

**Happy querying! 🚀**
