import argparse
import asyncio
import json

from rich.console import Console
from rich.table import Table

from app.config import get_settings
from app.gpu.benchmark import run_benchmark
from app.gpu.model_bootstrap import ModelBootstrapError, download_model_profile
from app.gpu.r2_storage import R2StorageError, upload_file_to_r2
from app.gpu.schemas import CandidateTier
from app.gpu.service import discover_ranked_offers


console = Console()


def _format_number(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:,.1f}{suffix}"


def _build_table(title: str, offers) -> Table:
    table = Table(title=title, show_lines=True, header_style="bold cyan")
    for name, justify in [
        ("#", "right"), ("GPU", "left"), ("VRAM", "right"),
        ("System RAM", "right"), ("Disk", "right"), ("USD / hr", "right"),
        ("24/7 est. / mo", "right"), ("Reliability", "right"), ("Benchmark", "center")
    ]:
        table.add_column(name, justify=justify, no_wrap=True)
    for index, ranked in enumerate(offers, start=1):
        offer = ranked.offer
        reliability = _format_number(offer.reliability * 100, "%") if offer.reliability is not None else "—"
        benchmark = "[green]Approved[/green]" if ranked.eligible_for_production else "[yellow]Required[/yellow]" if ranked.tier == CandidateTier.PRODUCTION_SCREENING else "[dim]Not tested[/dim]"
        table.add_row(
            str(index), offer.gpu_name, _format_number(offer.gpu_vram_gb, " GB"),
            _format_number(offer.system_ram_gb, " GB"), _format_number(offer.disk_gb, " GB"),
            f"${ranked.estimated_hourly_cost_usd:.3f}",
            f"${ranked.estimated_hourly_cost_usd * 730:,.2f}", reliability, benchmark,
        )
    return table


async def _offers(limit: int) -> None:
    offers = await discover_ranked_offers(get_settings(), limit=limit)
    if not offers:
        console.print("[yellow]No GPU offers matched the current search filters.[/yellow]")
        return
    production = [item for item in offers if item.tier == CandidateTier.PRODUCTION_SCREENING]
    experimental = [item for item in offers if item.tier == CandidateTier.EXPERIMENTAL]
    rejected = sum(1 for item in offers if item.tier == CandidateTier.REJECTED)
    console.print("[bold]Vast.ai GPU offer screening[/bold]\n[dim]Production candidates still require a matching LTX benchmark approval.[/dim]\n")
    if production:
        console.print(_build_table(f"Production candidates ({len(production)})", production))
    else:
        console.print("[yellow]No production candidates matched.[/yellow]")
    if experimental:
        console.print()
        console.print(_build_table(f"Experimental GPUs ({len(experimental)})", experimental))
    console.print(f"\nSummary | {len(offers)} offers | {len(production)} production candidates | {len(experimental)} experimental | {rejected} rejected")
    console.print("[dim]Monthly figures are 24/7 estimates. Rental actions are not performed by this command.[/dim]")


def _bootstrap_models(args) -> None:
    try:
        paths = download_model_profile(
            comfyui_dir=args.comfyui_dir,
            profile=args.profile,
            include_gemma_e2b=args.include_gemma_e2b,
        )
    except ModelBootstrapError as exc:
        console.print(f"[bold red]Model bootstrap failed:[/bold red] {exc}")
        raise
    console.print("[green]Model profile is ready.[/green]")
    for path in paths:
        console.print(f"  {path}")


async def _benchmark(args) -> None:
    settings = get_settings()
    workflow_path = args.workflow or settings.benchmark_workflow_path
    if not args.execute:
        console.print("[yellow]DRY RUN — no GPU will be rented.[/yellow]")
        console.print(f"Offer ID: {args.offer_id}")
        console.print(f"Workflow: {workflow_path}")
        console.print(f"Maximum test runtime: {settings.benchmark_max_runtime_minutes} minutes")
        console.print(f"Maximum estimated spend: ${settings.benchmark_max_spend_usd:.2f}")
        console.print("Use --execute to request a paid benchmark run.")
        return
    if not args.confirm:
        console.print("[red]Paid execution blocked. Add --confirm after reviewing the cost limits.[/red]")
        return
    try:
        result = await run_benchmark(settings, offer_id=args.offer_id, workflow_path=workflow_path)
        console.print_json(json.dumps(result, indent=2))
    except Exception as exc:
        console.print(f"[bold red]Benchmark failed:[/bold red] {exc}")
        raise


def _upload_r2(args) -> None:
    settings = get_settings()
    try:
        result = upload_file_to_r2(
            file_path=args.file,
            page_id=args.page_id,
            job_id=args.job_id,
            account_id=settings.r2_account_id,
            access_key_id=settings.r2_access_key_id.get_secret_value(),
            secret_access_key=settings.r2_secret_access_key.get_secret_value(),
            bucket=settings.r2_bucket,
        )
    except R2StorageError as exc:
        console.print(f"[bold red]R2 upload failed:[/bold red] {exc}")
        raise
    console.print("[green]Upload completed.[/green]")
    console.print_json(json.dumps(result, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="VidStudio command line")
    commands = parser.add_subparsers(dest="command", required=True)
    offers = commands.add_parser("offers", help="Search and rank GPU offers (read-only)")
    offers.add_argument("--limit", type=int, default=100)
    bootstrap = commands.add_parser("bootstrap-models", help="Download an LTX-2.5 model profile from Hugging Face")
    bootstrap.add_argument("--comfyui-dir", required=True, help="ComfyUI root directory on the GPU instance")
    bootstrap.add_argument("--profile", choices=["video", "video_audio", "video_enhanced"], default="video")
    bootstrap.add_argument("--include-gemma-e2b", action="store_true")

    upload = commands.add_parser("upload-r2", help="Upload a generated video to Cloudflare R2")
    upload.add_argument("--file", required=True, help="Local video file path")
    upload.add_argument("--page-id", required=True, help="Stable page slug, e.g. science")
    upload.add_argument("--job-id", required=True, help="Stable generation job ID")

    benchmark = commands.add_parser("benchmark", help="Run a controlled LTX benchmark on a temporary Vast.ai GPU")
    benchmark.add_argument("--offer-id", type=int, required=True)
    benchmark.add_argument("--workflow", type=str, default="")
    benchmark.add_argument("--execute", action="store_true", help="Enable paid execution (otherwise dry-run)")
    benchmark.add_argument("--confirm", action="store_true", help="Explicitly confirm the paid benchmark")
    args = parser.parse_args()
    if args.command == "offers":
        asyncio.run(_offers(args.limit))
    elif args.command == "bootstrap-models":
        _bootstrap_models(args)
    elif args.command == "upload-r2":
        _upload_r2(args)
    elif args.command == "benchmark":
        asyncio.run(_benchmark(args))


if __name__ == "__main__":
    main()
