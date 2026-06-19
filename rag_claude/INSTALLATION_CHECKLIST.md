# ✅ Installation Checklist

Step-by-step verification that everything is ready to run.

---

## Pre-Installation

- [ ] Python 3.11+ installed
  ```bash
  python --version  # Should show 3.11+
  ```

- [ ] Navigate to project directory
  ```bash
  cd /path/to/rag_claude
  pwd  # Should show rag_claude directory
  ```

---

## Step 1: Install Dependencies

Choose one option:

### Option A: Using Poetry (Recommended)
- [ ] Poetry installed
  ```bash
  poetry --version  # Should show version
  ```

- [ ] Install dependencies
  ```bash
  poetry install
  ```

- [ ] Verify installation
  ```bash
  poetry show streamlit  # Should show streamlit 1.40+
  poetry show anthropic  # Should show anthropic
  ```

### Option B: Using pip
- [ ] pip installed
  ```bash
  pip --version
  ```

- [ ] Install Streamlit
  ```bash
  pip install streamlit>=1.40
  ```

- [ ] Verify Streamlit
  ```bash
  streamlit --version  # Should show 1.40+
  ```

---

## Step 2: Configure Environment

- [ ] .env template exists
  ```bash
  ls -la .env.template  # File should exist
  ```

- [ ] Copy template to .env
  ```bash
  cp .env.template .env
  ```

- [ ] Edit .env file with your API keys
  - ANTHROPIC_API_KEY
  - OPENAI_API_KEY
  - TAVILY_API_KEY

- [ ] Verify .env exists
  ```bash
  test -f .env && echo "✓ Exists" || echo "✗ Missing"
  ```

---

## Step 3: Initialize Database

- [ ] Create data directory
  ```bash
  mkdir -p data
  ```

- [ ] Seed employees
  ```bash
  python -m data.seed_employees
  ```

- [ ] Verify database created
  ```bash
  ls -lah data/employees.db  # Should exist and be >100KB
  ```

---

## Step 4: Verify Project Structure

- [ ] Main files exist
  ```bash
  ls -lah streamlit_app.py              # Should exist
  ls -lah GET_STARTED_STREAMLIT.md      # Should exist
  ls -lah .streamlit/config.toml        # Should exist
  ```

- [ ] Launcher scripts exist
  ```bash
  ls -lah run_streamlit.sh              # Linux/Mac
  ls -lah run_streamlit.bat             # Windows
  ```

---

## Step 5: Test Core Modules

- [ ] Config module loads
  ```bash
  python -c "from config.settings import settings; print(settings.primary_model)"
  ```

- [ ] Database module loads
  ```bash
  python -c "from db.engine import get_engine; print('✓')"
  ```

- [ ] AppRunner imports correctly
  ```bash
  python -c "from runner.app_runner import get_app_runner; print('✓')"
  ```

---

## Step 6: Launch Application

### Using Launcher Script (Recommended)

**Linux/Mac:**
```bash
chmod +x run_streamlit.sh
./run_streamlit.sh
```

**Windows:**
```bash
run_streamlit.bat
```

### Manual Launch
```bash
streamlit run streamlit_app.py
```

---

## Step 7: Browser Access

- [ ] Browser opens to http://localhost:8501
- [ ] Page shows "🤖 Multi-Agent RAG System"
- [ ] Sidebar appears on right
- [ ] Chat input box at bottom

---

## Step 8: Verify Initialization

- [ ] Wait 10-15 seconds for startup
- [ ] Toast shows "✓ System initialized"
- [ ] Settings panel displays in sidebar
- [ ] No error messages in console

---

## Step 9: First Query Test

- [ ] Type a test query: "Who works in Tokyo?"
- [ ] Press Enter
- [ ] Spinner appears
- [ ] Response displays after 5-60 seconds
- [ ] Validation report shows below answer

---

## Troubleshooting

### Port Already in Use
```bash
streamlit run streamlit_app.py --server.port 8502
```

### Import Errors
- Run from project root directory
- Verify .env file exists with API keys

### Missing API Keys
- Edit .env and add your keys
- Don't leave keys blank

### Slow First Query
- First query takes 30-60s (normal - ingests data)
- Subsequent queries: 5-15 seconds

### Database Issues
```bash
# Delete and recreate
rm -rf data/employees.db data/chroma
python -m data.seed_employees
streamlit run streamlit_app.py
```

---

## Success Criteria

✅ All must be true:

- [ ] App launches without errors
- [ ] Chat input works
- [ ] At least one query works
- [ ] Validation report appears
- [ ] Sidebar shows all controls
- [ ] No Python errors

---

## Next Steps

1. Try example queries
2. Explore sidebar controls
3. Read GET_STARTED_STREAMLIT.md
4. Review STREAMLIT_FEATURES.md

---

**Ready to launch! 🚀**
