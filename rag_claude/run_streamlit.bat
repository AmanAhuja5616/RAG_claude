@echo off
REM Multi-Agent RAG System - Streamlit Launcher (Windows)

setlocal enabledelayedexpansion

echo.
echo 🚀 Multi-Agent RAG System - Streamlit App
echo ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
echo.

REM Check for .env file
if not exist .env (
    echo ⚠️  .env file not found. Creating from template...
    copy .env.template .env
    echo ✓ Created .env from template
    echo 📝 Edit .env to add your API keys
    echo.
)

REM Check if Poetry is available
where poetry >nul 2>nul
if errorlevel 1 (
    echo ⚠️  Poetry not found. Installing Streamlit with pip...
    pip install -q streamlit^>=1.40
) else (
    echo ✓ Poetry found
    poetry show streamlit >nul 2>nul
    if errorlevel 1 (
        echo 📦 Installing dependencies with Poetry...
        poetry install -q
        echo ✓ Dependencies installed
    ) else (
        echo ✓ Dependencies already installed
    )
)

REM Check database
if not exist data\employees.db (
    echo 📊 Employee database not found. Seeding...
    python -m data.seed_employees
    echo ✓ Database seeded
    echo.
)

REM Launch Streamlit
echo 🎯 Launching Streamlit app...
echo 📖 Open browser at: http://localhost:8501
echo ⌨️  Press Ctrl+C to stop
echo.

streamlit run streamlit_app.py

endlocal
