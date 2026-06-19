"""
CLI ingestion script.

Usage:
    python -m scripts.ingest_now                   # full startup ingestion
    python -m scripts.ingest_now --refresh Mumbai  # refresh one city
    python -m scripts.ingest_now --stats           # show collection stats
    python -m scripts.ingest_now --reset           # DELETE all data, re-ingest

This script can be run at any time:
  - On first deploy to pre-populate ChromaDB.
  - Via cron/scheduler to keep weather data fresh.
  - During development to reset and rebuild the knowledge base.

All operations are idempotent (deterministic IDs = no duplicates on re-run).
"""
from __future__ import annotations

import argparse
import asyncio
import sys

import structlog
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from config.settings import settings
from ingestion.harvester_runner import (
    run_location_refresh,
    run_startup_ingestion,
)
from models.employee import CANONICAL_LOCATIONS
from rag.chroma_store import collection_stats, reset_collection

logger = structlog.get_logger(__name__)
console = Console()


# ── Argument parser ────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ingest_now",
        description="Multi-Agent RAG — ChromaDB ingestion tool",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--refresh",
        metavar="LOCATION",
        help=(
            "Refresh weather data for a single canonical location. "
            "Example: --refresh 'Mumbai, India'"
        ),
    )
    group.add_argument(
        "--stats",
        action="store_true",
        help="Print collection statistics and exit.",
    )
    group.add_argument(
        "--reset",
        action="store_true",
        help="DELETE all ChromaDB data and run full ingestion from scratch.",
    )
    parser.add_argument(
        "--weather-per-city",
        type=int,
        default=3,
        metavar="N",
        help="Tavily results per city for weather ingestion (default: 3).",
    )
    parser.add_argument(
        "--news",
        type=int,
        default=10,
        metavar="N",
        help="Number of news articles to fetch (default: 10).",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=3,
        metavar="N",
        help="Max concurrent Tavily API calls (default: 3).",
    )
    return parser


# ── Stats display ──────────────────────────────────────────────────────────────

async def show_stats() -> None:
    stats = await collection_stats()

    console.print(
        Panel(
            f"[bold cyan]Collection:[/bold cyan] {stats['collection_name']}\n"
            f"[bold cyan]Total documents:[/bold cyan] {stats['total_documents']}",
            title="ChromaDB Knowledge Base",
            border_style="cyan",
        )
    )

    # Source type breakdown
    src_table = Table(title="By Source Type", show_lines=True)
    src_table.add_column("Source Type", style="cyan")
    src_table.add_column("Documents", justify="right", style="magenta")
    for src, count in stats["by_source_type"].items():
        src_table.add_row(src, str(count))
    console.print(src_table)

    # Location breakdown
    if stats["by_location"]:
        loc_table = Table(title="By Location", show_lines=True)
        loc_table.add_column("Location", style="cyan")
        loc_table.add_column("Documents", justify="right", style="magenta")
        loc_table.add_column("Status", style="green")

        covered = set(stats["by_location"].keys())
        for loc in CANONICAL_LOCATIONS:
            count = stats["by_location"].get(loc, 0)
            status = "✓ covered" if count > 0 else "[red]✗ missing[/red]"
            loc_table.add_row(loc, str(count), status)
        console.print(loc_table)

        missing = [l for l in CANONICAL_LOCATIONS if l not in covered]
        if missing:
            console.print(f"[yellow]⚠ {len(missing)} location(s) missing data:[/yellow]")
            for m in missing:
                console.print(f"  • {m}")


# ── Full ingestion ─────────────────────────────────────────────────────────────

async def run_full_ingestion(
    weather_per_city: int,
    news_count: int,
    concurrency: int,
) -> None:
    console.print(
        Panel(
            f"[bold]Starting full ingestion[/bold]\n"
            f"Weather: {weather_per_city} results × {len(CANONICAL_LOCATIONS)} cities\n"
            f"News: {news_count} articles\n"
            f"Concurrency: {concurrency} simultaneous Tavily calls",
            title="🚀 Ingestion",
            border_style="green",
        )
    )

    with console.status("[bold green]Fetching weather and news from Tavily…") as status:
        summary = await run_startup_ingestion(
            weather_results_per_city=weather_per_city,
            news_results=news_count,
            concurrency=concurrency,
        )

    # Results table
    results_table = Table(title="Ingestion Results", show_lines=True)
    results_table.add_column("Location", style="cyan")
    results_table.add_column("Weather Chunks", justify="right", style="magenta")
    results_table.add_column("Status", style="green")

    for loc in CANONICAL_LOCATIONS:
        chunks = summary["weather_by_location"].get(loc, 0)
        status_str = "✓" if chunks > 0 else "[red]✗ 0 chunks[/red]"
        results_table.add_row(loc, str(chunks), status_str)

    console.print(results_table)

    console.print(
        f"\n[bold green]✓ Total chunks stored:[/bold green] {summary['total_chunks_stored']}\n"
        f"[green]  Weather:[/green] {summary['total_chunks_stored'] - summary['news_chunks_stored']} chunks\n"
        f"[green]  News:[/green] {summary['news_chunks_stored']} chunks "
        f"({summary['news_articles_fetched']} articles)"
    )

    if summary["weather_errors"]:
        console.print(f"\n[yellow]⚠ {len(summary['weather_errors'])} location(s) had errors:[/yellow]")
        for err in summary["weather_errors"]:
            console.print(f"  • {err['location']}: {err['error']}")


# ── Single location refresh ────────────────────────────────────────────────────

async def run_refresh(location: str) -> None:
    # Fuzzy match: accept partial input
    matched = None
    lower = location.lower()
    for canonical in CANONICAL_LOCATIONS:
        if lower in canonical.lower() or canonical.lower() in lower:
            matched = canonical
            break

    if not matched:
        console.print(
            f"[red]✗ '{location}' did not match any canonical location.[/red]\n"
            "Valid locations:"
        )
        for loc in CANONICAL_LOCATIONS:
            console.print(f"  • {loc}")
        sys.exit(1)

    console.print(f"[cyan]Refreshing weather for:[/cyan] {matched}")

    with console.status(f"[bold green]Fetching from Tavily…"):
        result = await run_location_refresh(matched)

    if result["refreshed"]:
        console.print(
            f"[green]✓ Refreshed {matched}: "
            f"{result['chunks_stored']} chunks stored.[/green]"
        )
    else:
        console.print(
            f"[red]✗ Refresh failed for {matched}: {result['error']}[/red]"
        )
        sys.exit(1)


# ── Entry point ────────────────────────────────────────────────────────────────

async def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    console.print(
        Panel(
            "Multi-Agent RAG — ChromaDB Ingestion Tool\n"
            f"[dim]Chroma path: {settings.chroma_persist_path}[/dim]",
            border_style="blue",
        )
    )

    if args.stats:
        await show_stats()

    elif args.reset:
        console.print("[bold red]⚠ This will DELETE all ChromaDB data and re-ingest.[/bold red]")
        confirm = input("Type 'yes' to confirm: ").strip().lower()
        if confirm != "yes":
            console.print("[yellow]Cancelled.[/yellow]")
            return
        with console.status("[bold red]Deleting collection…"):
            await reset_collection()
        console.print("[green]Collection reset. Starting fresh ingestion…[/green]")
        await run_full_ingestion(args.weather_per_city, args.news, args.concurrency)

    elif args.refresh:
        await run_refresh(args.refresh)

    else:
        await run_full_ingestion(args.weather_per_city, args.news, args.concurrency)

    # Always show final stats
    console.print("\n[bold]Current collection state:[/bold]")
    await show_stats()


if __name__ == "__main__":
    asyncio.run(main())
