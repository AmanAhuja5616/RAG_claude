# Multi-Agent RAG System — Dockerfile
# Python 3.11 slim image with Poetry dependency management

FROM python:3.11-slim

# Metadata
LABEL maintainer="multi-agent-rag"
LABEL description="Multi-agent RAG system: Employee DB + Weather Intelligence"

# Prevent Python from writing .pyc files and buffering stdout
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Install Poetry
ENV POETRY_VERSION=1.8.2
ENV POETRY_HOME=/opt/poetry
ENV POETRY_VENV=/opt/poetry-venv
ENV PATH="${POETRY_HOME}/bin:${PATH}"

RUN curl -sSL https://install.python-poetry.org | python3 - \
    && poetry config virtualenvs.create false

# Copy dependency files first (layer caching)
COPY pyproject.toml ./

# Install dependencies (no dev deps in production)
RUN poetry install --no-interaction --no-ansi --no-dev

# Copy application source
COPY . .

# Create data directories for ChromaDB and SQLite
RUN mkdir -p data/chroma data/sessions

# Default command: interactive chat
CMD ["python", "main.py"]
