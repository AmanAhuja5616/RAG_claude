"""
Configuration management via pydantic-settings.

Loads from .env file or environment variables. All fields match .env.template.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM Providers
    anthropic_api_key: str = "sk-ant-your-key-here"
    openai_api_key: str = "sk-your-key-here"
    litellm_log: str = "INFO"

    # Search
    tavily_api_key: str = "tvly-your-key-here"

    # Storage
    sqlite_db_path: str = "data/sessions.db"
    chroma_persist_path: str = "data/chroma"
    employee_db_url: str = "sqlite+aiosqlite:///data/employees.db"

    # Agent config
    primary_model: str = "litellm/anthropic/claude-3-5-sonnet-20241022"
    fallback_model: str = "gpt-4o"
    lightweight_model: str = "gpt-4o-mini"

    # Safety
    validator_pass_threshold: float = 0.80
    max_revision_loops: int = 2
    human_gate_enabled: bool = True

    # Ingestion
    weather_refresh_hours: int = 6
    news_refresh_hours: int = 12
    tavily_max_results: int = 10

    # Logging
    log_level: str = "INFO"

    @property
    def employee_db_url_sync(self) -> str:
        """
        Return a sync-compatible version of employee_db_url.

        Converts +aiosqlite to regular sqlite and +asyncpg to +psycopg2
        for use in synchronous contexts (e.g., Alembic migrations).
        """
        url = self.employee_db_url
        url = url.replace("+aiosqlite", "")
        url = url.replace("+asyncpg", "+psycopg2")
        return url


# Module-level singleton
settings = Settings()
