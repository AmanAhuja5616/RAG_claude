"""
main.py — Application entry point.

Usage:
    python main.py                        # interactive chat (default)
    python main.py --user alice           # use a named user session
    python main.py --query "..."          # single non-interactive query
    python main.py --no-ingest            # skip startup Tavily ingestion
    python main.py --seed-db              # seed the employee DB and exit
    python main.py --ingest-only          # run ingestion only and exit

Examples:
    # Start the chat REPL
    python main.py

    # One-shot query (useful for scripting/testing)
    python main.py --query "What is the weather where Raghav works?"

    # Seed DB + ingest data, then start chat
    python main.py --seed-db

Startup order:
    1. Seed employee DB (if --seed-db or DB is empty)
    2. Initialise AppRunner (DB engine, ChromaDB, agents)
    3. Run startup ingestion if ChromaDB is empty
    4. Start REPL (or run single query if --query is set)
"""
from __future__ import annotations

import argparse
import asyncio
import sys

import structlog
from rich.console import Console

logger = structlog.get_logger(__name__)
console = Console()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main",
        description="Multi-Agent RAG System — Employee + Weather Intelligence",
    )
    parser.add_argument(
        "--user",
        default="default_user",
        metavar="USER_ID",
        help="User ID for session isolation (default: 'default_user').",
    )
    parser.add_argument(
        "--query",
        metavar="QUERY",
        help="Run a single query non-interactively and exit.",
    )
    parser.add_argument(
        "--no-ingest",
        action="store_true",
        help="Skip Tavily startup ingestion even if ChromaDB is empty.",
    )
    parser.add_argument(
        "--seed-db",
        action="store_true",
        help="Seed the Employee database with 500 rows, then continue.",
    )
    parser.add_argument(
        "--ingest-only",
        action="store_true",
        help="Run ingestion pipeline and exit (no REPL).",
    )
    return parser


async def maybe_seed_db() -> None:
    """Seed the Employee table if it has fewer than 500 rows."""
    from sqlalchemy import func, select, text
    from sqlalchemy.ext.asyncio import AsyncSession
    from db.engine import get_engine, create_all_tables
    from models.employee import Employee

    engine = get_engine()
    await create_all_tables()

    async with AsyncSession(engine) as session:
        result = await session.execute(select(func.count(Employee.employee_id)))
        count = result.scalar_one()

    if count >= 500:
        console.print(f"[dim]Employee DB already seeded ({count} rows).[/dim]")
        return

    console.print(f"[yellow]Employee DB has {count} rows — seeding now…[/yellow]")
    from data.seed_employees import seed_employees
    await seed_employees()
    console.print("[green]✓ Employee DB seeded.[/green]")


async def run_single_query(user_id: str, query: str, auto_ingest: bool) -> None:
    """Run one query, print the result, and exit."""
    from rag.chroma_store import collection_stats
    from ingestion.harvester_runner import run_startup_ingestion
    from runner.app_runner import get_app_runner

    runner = get_app_runner()

    with console.status("[bold green]Initialising…"):
        await runner.initialise()

    if auto_ingest:
        stats = await collection_stats()
        if stats["total_documents"] == 0:
            with console.status("[bold yellow]Running startup ingestion…"):
                await run_startup_ingestion()

    with console.status("[bold blue]Running query…"):
        result = await runner.run_query(user_id=user_id, query=query)

    console.print()
    if result.error:
        console.print(f"[red]Error:[/red] {result.error}")
        console.print(f"[dim]{result.answer}[/dim]")
        sys.exit(1)

    from rich.markdown import Markdown
    from rich.rule import Rule

    console.print(Rule("[bold]Answer[/bold]"))
    console.print(Markdown(result.answer))
    console.print(Rule(style="dim"))

    if result.validation_report:
        r = result.validation_report
        verdict_colour = {"PASS": "green", "REVISE": "yellow", "REJECT": "red"}[r.verdict]
        console.print(
            f"[{verdict_colour}]Verdict:[/{verdict_colour}] {r.verdict}  "
            f"Score: {r.groundedness_score:.2f}  "
            f"Revisions: {result.revision_attempts}"
        )

    if result.used_fallback:
        console.print(f"[yellow]⚡ Used fallback model ({result.validation_report})[/yellow]")


async def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    # ── Seed DB if requested or if it's empty ──────────────────────────────────
    if args.seed_db:
        await maybe_seed_db()

    # ── Ingest-only mode ───────────────────────────────────────────────────────
    if args.ingest_only:
        from scripts.ingest_now import run_full_ingestion
        await run_full_ingestion(weather_per_city=3, news_count=10, concurrency=3)
        return

    # ── Single query mode ──────────────────────────────────────────────────────
    if args.query:
        await run_single_query(
            user_id=args.user,
            query=args.query,
            auto_ingest=not args.no_ingest,
        )
        return

    # ── Interactive REPL mode (default) ───────────────────────────────────────
    from cli.chat import run_chat
    await run_chat(
        user_id=args.user,
        auto_ingest=not args.no_ingest,
    )


if __name__ == "__main__":
    asyncio.run(main())
