"""
Interactive conversational CLI — the primary user interface.

Usage:
    python main.py               # starts the REPL
    python main.py --user alice  # use a specific user ID (separate session)
    python main.py --no-trace    # suppress span output in the terminal

Features:
  - Full multi-turn conversation with SQLiteSession memory
  - Rich-formatted output with colour-coded agent verdicts
  - Real-time display of: verdict, groundedness score, revision attempts,
    fallback indicator, source citations
  - HumanGate approval prompts rendered inline
  - Slash commands: /exit, /history, /stats, /refresh <location>, /help

The CLI is intentionally single-user. For multi-user deployments, wrap
AppRunner.run_query() in a FastAPI endpoint instead.
"""
from __future__ import annotations

import asyncio
import uuid
from typing import Optional

import structlog
from rich import box
from rich.columns import Columns
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from config.settings import settings
from ingestion.harvester_runner import run_startup_ingestion, run_location_refresh
from models.schemas import ValidationReport
from rag.chroma_store import collection_stats
from runner.app_runner import get_app_runner, QueryResult

logger = structlog.get_logger(__name__)
console = Console()

# ─────────────────────────────────────────────────────────────────────────────
# Display helpers
# ─────────────────────────────────────────────────────────────────────────────

BANNER = """
[bold blue]╔══════════════════════════════════════════════════════╗[/bold blue]
[bold blue]║[/bold blue]  [bold white]Multi-Agent RAG System[/bold white]                              [bold blue]║[/bold blue]
[bold blue]║[/bold blue]  [dim]Claude (primary) · GPT-4o (fallback) · Tavily[/dim]    [bold blue]║[/bold blue]
[bold blue]║[/bold blue]  [dim]Employee DB · ChromaDB · ValidatorSentinel[/dim]       [bold blue]║[/bold blue]
[bold blue]╚══════════════════════════════════════════════════════╝[/bold blue]
Type [bold cyan]/help[/bold cyan] to see available commands.
"""

HELP_TEXT = """
[bold]Available commands:[/bold]

  [cyan]/help[/cyan]                   Show this help message
  [cyan]/exit[/cyan]  [cyan]/quit[/cyan]            Exit the chat
  [cyan]/stats[/cyan]                  Show ChromaDB knowledge base statistics
  [cyan]/history[/cyan]               Show recent queries from your session
  [cyan]/refresh <location>[/cyan]    Force-refresh weather for a canonical location
                          Example: /refresh Mumbai, India
  [cyan]/clear[/cyan]                  Clear the screen

[bold]Example queries:[/bold]
  • What's the weather like where Raghav works?
  • How many employees work in Engineering?
  • Who works in the Tokyo office?
  • What's the latest news?
  • What department is she in?  [dim](follow-up uses session memory)[/dim]
"""


def _render_verdict_badge(report: Optional[ValidationReport]) -> Text:
    if report is None:
        return Text("◌ No validation", style="dim")
    if report.verdict == "PASS":
        return Text(f"✓ PASS  score={report.groundedness_score:.2f}", style="bold green")
    if report.verdict == "REVISE":
        return Text(f"⚠ REVISE  score={report.groundedness_score:.2f}", style="bold yellow")
    return Text(f"✗ REJECT  score={report.groundedness_score:.2f}", style="bold red")


def _render_result_metadata(result: QueryResult) -> Table:
    """Build a small metadata table shown below each answer."""
    meta = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    meta.add_column("key", style="dim", no_wrap=True)
    meta.add_column("value")

    meta.add_row("Verdict", _render_verdict_badge(result.validation_report))

    if result.revision_attempts > 0:
        meta.add_row(
            "Revisions",
            Text(str(result.revision_attempts), style="yellow"),
        )

    if result.used_fallback:
        meta.add_row(
            "Model",
            Text(f"⚡ Fell back to {settings.fallback_model}", style="yellow"),
        )
    else:
        meta.add_row("Model", Text(settings.primary_model.split("/")[-1], style="green"))

    if result.validation_report and result.validation_report.source_citations:
        citations = "\n".join(
            f"• {c}" for c in result.validation_report.source_citations[:3]
        )
        meta.add_row("Sources", Text(citations, style="blue"))

    if result.validation_report and result.validation_report.hallucination_flags:
        flags = ", ".join(result.validation_report.hallucination_flags)
        meta.add_row("Flags", Text(flags, style="red"))

    return meta


# ─────────────────────────────────────────────────────────────────────────────
# Slash command handlers
# ─────────────────────────────────────────────────────────────────────────────

async def _cmd_stats() -> None:
    stats = await collection_stats()
    console.print(
        Panel(
            f"[cyan]Collection:[/cyan] {stats['collection_name']}\n"
            f"[cyan]Total documents:[/cyan] {stats['total_documents']}\n"
            f"[cyan]Weather:[/cyan] {stats['by_source_type'].get('weather', 0)}  "
            f"[cyan]News:[/cyan] {stats['by_source_type'].get('news', 0)}",
            title="📊 Knowledge Base Stats",
            border_style="cyan",
        )
    )
    if stats["by_location"]:
        t = Table(title="By Location", box=box.SIMPLE, show_lines=False)
        t.add_column("Location", style="cyan")
        t.add_column("Docs", justify="right")
        for loc, cnt in sorted(stats["by_location"].items(), key=lambda x: -x[1]):
            t.add_row(loc, str(cnt))
        console.print(t)


async def _cmd_refresh(location_arg: str) -> None:
    if not location_arg.strip():
        console.print("[red]Usage: /refresh <canonical location>[/red]")
        return
    console.print(f"[cyan]Refreshing:[/cyan] {location_arg}")
    with console.status("[bold green]Fetching from Tavily…"):
        result = await run_location_refresh(location_arg.strip())
    if result["refreshed"]:
        console.print(
            f"[green]✓ {result['location']}:[/green] {result['chunks_stored']} chunks stored."
        )
    else:
        console.print(f"[red]✗ Refresh failed:[/red] {result['error']}")


def _cmd_help() -> None:
    console.print(HELP_TEXT)


def _cmd_clear() -> None:
    console.clear()
    console.print(BANNER)


# ─────────────────────────────────────────────────────────────────────────────
# Main REPL
# ─────────────────────────────────────────────────────────────────────────────

async def run_chat(
    user_id: Optional[str] = None,
    auto_ingest: bool = True,
) -> None:
    """
    Start the interactive REPL.

    Args:
        user_id:     Stable user ID for session isolation. Auto-generated if None.
        auto_ingest: If True, runs startup ingestion if ChromaDB is empty.
    """
    if user_id is None:
        user_id = f"cli_{uuid.uuid4().hex[:8]}"

    console.print(BANNER)

    # ── Startup: initialise runner ─────────────────────────────────────────────
    runner = get_app_runner()
    with console.status("[bold green]Initialising system…"):
        await runner.initialise()
    console.print("[green]✓ System ready[/green]")

    # ── Startup: auto-ingest if ChromaDB is empty ──────────────────────────────
    if auto_ingest:
        stats = await collection_stats()
        if stats["total_documents"] == 0:
            console.print(
                Panel(
                    "ChromaDB is empty. Running startup ingestion for all 15 cities…\n"
                    "[dim]This takes ~30 seconds on first run.[/dim]",
                    border_style="yellow",
                    title="📡 Initial Data Load",
                )
            )
            with console.status("[bold yellow]Fetching weather and news from Tavily…"):
                summary = await run_startup_ingestion()
            console.print(
                f"[green]✓ Ingestion complete:[/green] "
                f"{summary['total_chunks_stored']} chunks stored across "
                f"{len(summary['weather_by_location'])} cities."
            )

    console.print(f"\n[dim]Session ID: {user_id}[/dim]")
    console.print(Rule(style="dim"))

    # ── REPL loop ──────────────────────────────────────────────────────────────
    recent_queries: list[str] = []

    while True:
        try:
            user_input = Prompt.ask("\n[bold cyan]You[/bold cyan]").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Use /exit to quit.[/dim]")
            continue

        if not user_input:
            continue

        # ── Slash commands ─────────────────────────────────────────────────────
        lower = user_input.lower()

        if lower in ("/exit", "/quit", "exit", "quit"):
            console.print("[dim]Goodbye.[/dim]")
            break

        if lower == "/help":
            _cmd_help()
            continue

        if lower == "/clear":
            _cmd_clear()
            continue

        if lower == "/stats":
            await _cmd_stats()
            continue

        if lower == "/history":
            if recent_queries:
                console.print("[bold]Recent queries:[/bold]")
                for i, q in enumerate(recent_queries[-5:], 1):
                    console.print(f"  {i}. {q}")
            else:
                console.print("[dim]No queries yet this session.[/dim]")
            continue

        if lower.startswith("/refresh "):
            await _cmd_refresh(user_input[9:])
            continue

        if lower.startswith("/"):
            console.print(f"[red]Unknown command: {user_input}[/red]  Type /help for available commands.")
            continue

        # ── Run query ──────────────────────────────────────────────────────────
        recent_queries.append(user_input)

        with console.status("[bold blue]Thinking…[/bold blue]"):
            result = await runner.run_query(user_id=user_id, query=user_input)

        console.print()
        console.print(Rule("[bold blue]NEXUS[/bold blue]", style="blue"))

        if result.error:
            console.print(
                Panel(
                    f"[red]{result.answer}[/red]\n\n[dim]Error: {result.error}[/dim]",
                    border_style="red",
                    title="⚠ Error",
                )
            )
        else:
            # Render answer as Markdown (supports bold, lists, code blocks)
            console.print(Markdown(result.answer))
            console.print()
            console.print(_render_result_metadata(result))

        console.print(Rule(style="dim"))
