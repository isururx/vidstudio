import argparse
import asyncio

from rich.console import Console
from rich.table import Table

from app.config import get_settings
from app.gpu.schemas import CandidateTier
from app.gpu.service import discover_ranked_offers


console = Console()


def _format_number(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:,.1f}{suffix}"


def _build_table(title: str, offers) -> Table:
    table = Table(
        title=title,
        show_lines=True,
        header_style="bold cyan",
    )
    table.add_column("#", justify="right", style="dim", no_wrap=True)
    table.add_column("GPU", style="bold", no_wrap=True)
    table.add_column("VRAM", justify="right", no_wrap=True)
    table.add_column("System RAM", justify="right", no_wrap=True)
    table.add_column("Disk", justify="right", no_wrap=True)
    table.add_column("USD / hr", justify="right", style="green", no_wrap=True)
    table.add_column("24/7 est. / mo", justify="right", no_wrap=True)
    table.add_column("Reliability", justify="right", no_wrap=True)
    table.add_column("Benchmark", justify="center", no_wrap=True)

    for index, ranked in enumerate(offers, start=1):
        offer = ranked.offer
        monthly = ranked.estimated_hourly_cost_usd * 730
        reliability = (
            _format_number(offer.reliability * 100, "%")
            if offer.reliability is not None
            else "—"
        )
        benchmark = (
            "[green]Approved[/green]"
            if ranked.eligible_for_production
            else "[yellow]Required[/yellow]"
            if ranked.tier == CandidateTier.PRODUCTION_SCREENING
            else "[dim]Not tested[/dim]"
        )
        table.add_row(
            str(index),
            offer.gpu_name,
            _format_number(offer.gpu_vram_gb, " GB"),
            _format_number(offer.system_ram_gb, " GB"),
            _format_number(offer.disk_gb, " GB"),
            f"${ranked.estimated_hourly_cost_usd:.3f}",
            f"${monthly:,.2f}",
            reliability,
            benchmark,
        )
    return table


async def _offers(limit: int) -> None:
    offers = await discover_ranked_offers(get_settings(), limit=limit)

    if not offers:
        console.print("[yellow]No GPU offers matched the current search filters.[/yellow]")
        return

    production_candidates = [
        item for item in offers if item.tier == CandidateTier.PRODUCTION_SCREENING
    ]
    experimental = [
        item for item in offers if item.tier == CandidateTier.EXPERIMENTAL
    ]
    rejected_count = sum(1 for item in offers if item.tier == CandidateTier.REJECTED)
    approved_count = sum(1 for item in offers if item.eligible_for_production)

    console.print(
        "[bold]Vast.ai GPU offer screening[/bold]\n"
        "[dim]Production candidates meet the configured hardware and price screening "
        "targets, but still require a matching LTX-2.5 benchmark approval. "
        "Experimental offers are shown separately for testing.[/dim]\n"
    )

    if production_candidates:
        console.print(
            _build_table(
                f"Production candidates ({len(production_candidates)})",
                production_candidates,
            )
        )
    else:
        console.print("[yellow]No production candidates matched the current criteria.[/yellow]")

    if experimental:
        console.print()
        console.print(_build_table(f"Experimental GPUs ({len(experimental)})", experimental))

    console.print(
        "\n[bold]Summary[/bold] "
        f"| {len(offers)} offers shown"
        f" | {len(production_candidates)} production candidates"
        f" | {len(experimental)} experimental"
        f" | {rejected_count} rejected"
        f" | {approved_count} benchmark-approved"
    )
    console.print(
        "[dim]24/7 monthly estimate assumes 730 hours; actual batch cost depends on "
        "runtime. GPU rental actions remain disabled.[/dim]"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="VidStudio command line")
    commands = parser.add_subparsers(dest="command", required=True)
    offers = commands.add_parser("offers", help="Search and rank GPU offers (read-only)")
    offers.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    if args.command == "offers":
        asyncio.run(_offers(args.limit))


if __name__ == "__main__":
    main()
