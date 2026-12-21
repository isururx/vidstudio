import argparse
import asyncio

from rich.console import Console
from rich.table import Table

from app.config import get_settings
from app.gpu.service import discover_ranked_offers


console = Console()


def _format_number(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:,.1f}{suffix}"


async def _offers(limit: int) -> None:
    offers = await discover_ranked_offers(get_settings(), limit=limit)

    if not offers:
        console.print("[yellow]No GPU offers matched the current search filters.[/yellow]")
        return

    table = Table(
        title="Vast.ai GPU Offers",
        caption="24/7 monthly estimate assumes 730 hours. It is not a prediction of your batch-generation cost.",
        show_lines=True,
        header_style="bold cyan",
    )
    table.add_column("#", justify="right", style="dim", no_wrap=True)
    table.add_column("GPU", style="bold")
    table.add_column("VRAM", justify="right")
    table.add_column("System RAM", justify="right")
    table.add_column("Disk", justify="right")
    table.add_column("USD / hr", justify="right", style="green")
    table.add_column("24/7 est. / mo", justify="right")
    table.add_column("Reliability", justify="right")
    table.add_column("Tier")
    table.add_column("Production", justify="center")

    for index, ranked in enumerate(offers, start=1):
        offer = ranked.offer
        monthly = ranked.estimated_hourly_cost_usd * 730
        tier = ranked.tier.value.replace("_", " ").title()
        production = "[green]YES[/green]" if ranked.eligible_for_production else "[yellow]No[/yellow]"
        reliability = _format_number(offer.reliability * 100, "%") if offer.reliability is not None else "—"

        table.add_row(
            str(index),
            offer.gpu_name,
            _format_number(offer.gpu_vram_gb, " GB"),
            _format_number(offer.system_ram_gb, " GB"),
            _format_number(offer.disk_gb, " GB"),
            f"${ranked.estimated_hourly_cost_usd:.3f}",
            f"${monthly:,.2f}",
            reliability,
            tier,
            production,
        )

    console.print(table)
    eligible_count = sum(1 for item in offers if item.eligible_for_production)
    console.print(
        f"\n[bold]{len(offers)}[/bold] offers displayed | "
        f"[green]{eligible_count} production-approved[/green] | "
        "GPU rental actions are [bold red]disabled[/bold red]."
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
