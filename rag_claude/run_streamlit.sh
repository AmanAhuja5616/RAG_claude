#!/bin/bash

# Multi-Agent RAG System - Streamlit Launcher
# This script handles setup and launches the Streamlit app

set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "🚀 Multi-Agent RAG System - Streamlit App"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""

# Check for .env file
if [ ! -f .env ]; then
    echo "⚠️  .env file not found. Creating from template..."
    cp .env.template .env
    echo "✓ Created .env from template"
    echo "📝 Edit .env to add your API keys"
    echo ""
fi

# Check if dependencies are installed
if ! command -v poetry &> /dev/null; then
    echo "⚠️  Poetry not found. Installing dependencies with pip..."
    pip install -q streamlit>=1.40
else
    echo "✓ Poetry found"
    if ! poetry show streamlit &> /dev/null; then
        echo "📦 Installing dependencies with Poetry..."
        poetry install -q
        echo "✓ Dependencies installed"
    else
        echo "✓ Dependencies already installed"
    fi
fi

# Check database
if [ ! -f data/employees.db ]; then
    echo "📊 Employee database not found. Seeding..."
    python -m data.seed_employees
    echo "✓ Database seeded"
    echo ""
fi

# Launch Streamlit
echo "🎯 Launching Streamlit app..."
echo "📖 Open browser at: http://localhost:8501"
echo "⌨️  Press Ctrl+C to stop"
echo ""

streamlit run streamlit_app.py
