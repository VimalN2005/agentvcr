"""Typer + Rich CLI for inspecting, diffing, and managing AgentVCR traces."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agentvcr.analytics import analyze_trace
from agentvcr.cassettes import export_golden_jsonl, read_cassette, write_cassette
from agentvcr.debugger import TimeTravelDebugger
from agentvcr.exceptions import TraceNotFoundError
from agentvcr.hashing import build_prompt_drift_diff
from agentvcr.models import MatchMode
from agentvcr.reporting import render_pr_scorecard
from agentvcr.scanner import scan_cassette_file, scan_trace
from agentvcr.storage import TraceStore
from agentvcr.suite import audit_all_traces
from agentvcr.viewer import write_trace_html

app = typer.Typer(
    name="agentvcr",
    help="AgentVCR: Deterministic AI Agent Replay & Time-Travel Debugger CLI.",
    no_args_is_help=True,
)
console = Console()

DB_OPTION = typer.Option(".agentvcr/traces.db", "--db", help="Path to AgentVCR SQLite trace DB.")


@app.command("list")
def list_traces(
    db: Path = DB_OPTION,
    limit: int = typer.Option(30, "--limit", "-n", help="Maximum traces to show."),
) -> None:
    """List recorded and forked agent traces."""
    store = TraceStore(db)
    try:
        traces = store.list_traces(limit=limit)
    finally:
        store.close()

    if not traces:
        console.print(f"[yellow]No traces found in {db}[/yellow]")
        return

    table = Table(title=f"AgentVCR Traces ({db})", show_lines=False)
    table.add_column("Trace ID", style="cyan", no_wrap=True)
    table.add_column("Name", style="bold white")
    table.add_column("Steps", justify="right")
    table.add_column("Cost ($)", justify="right", style="green")
    table.add_column("Latency (ms)", justify="right")
    table.add_column("Fork Origin", style="magenta")
    table.add_column("Created (UTC)", style="dim")

    for t in traces:
        fork_info = f"{t.parent_trace_id}@{t.fork_step}" if t.parent_trace_id else "-"
        table.add_row(
            t.trace_id,
            t.name,
            str(t.total_steps),
            f"{t.total_cost_usd:.5f}",
            f"{t.total_latency_ms:.1f}",
            fork_info,
            t.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        )
    console.print(table)


@app.command("inspect")
def inspect_trace(
    trace: str = typer.Argument(..., help="Trace ID or name to inspect."),
    db: Path = DB_OPTION,
    show_payloads: bool = typer.Option(False, "--payloads", "-p", help="Print step payloads."),
) -> None:
    """Inspect a recorded trace timeline step-by-step."""
    store = TraceStore(db)
    try:
        meta, steps = store.get_trace(trace)
    except TraceNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()

    fork_line = (
        f"\nForked From: [magenta]{meta.parent_trace_id}[/magenta] at step {meta.fork_step}"
        if meta.parent_trace_id
        else ""
    )
    console.print(
        Panel(
            f"[bold cyan]{meta.name}[/bold cyan] ([dim]{meta.trace_id}[/dim])\n"
            f"Agent: {meta.agent_name} | Steps: {meta.total_steps} | "
            f"Recorded Cost: [green]${meta.total_cost_usd:.5f}[/green] | "
            f"Recorded Latency: {meta.total_latency_ms:.1f} ms{fork_line}",
            title="Trace Summary",
        )
    )

    table = Table(show_lines=show_payloads)
    table.add_column("#", justify="right", style="cyan")
    table.add_column("Type", style="bold")
    table.add_column("Target")
    table.add_column("Hash (prefix)", style="dim")
    table.add_column("Latency", justify="right")
    table.add_column("Tokens", justify="right")
    table.add_column("Safety", style="yellow")

    for step in steps:
        target = step.url or step.tool_name or "-"
        if step.side_effect:
            target = f"{target} [red](side-effect)[/red]"
        tokens = f"{step.tokens_in}/{step.tokens_out}" if (step.tokens_in or step.tokens_out) else "-"
        safety_parts = []
        if step.redaction_count:
            safety_parts.append(f"redacted:{step.redaction_count}")
        if step.serialization_warnings:
            safety_parts.append(f"warn:{len(step.serialization_warnings)}")
        if step.tool_error:
            safety_parts.append(f"[red]err:{step.tool_error['type']}[/red]")

        table.add_row(
            str(step.step_index),
            step.event_type.value,
            target,
            step.request_hash[:12],
            f"{step.latency_ms:.1f}ms",
            tokens,
            ", ".join(safety_parts) or "ok",
        )

    console.print(table)
    if show_payloads:
        for step in steps:
            console.print(
                Panel(
                    json.dumps(
                        {
                            "request_body": step.request_body,
                            "response_body": step.response_body,
                            "tool_args": step.tool_args,
                            "tool_kwargs": step.tool_kwargs,
                            "tool_result": step.tool_result,
                            "tool_error": step.tool_error,
                        },
                        indent=2,
                        ensure_ascii=False,
                    ),
                    title=f"Step {step.step_index} ({step.event_type.value})",
                )
            )


@app.command("diff")
def diff_traces(
    trace_a: str = typer.Argument(..., help="Baseline trace ID or name."),
    trace_b: str = typer.Argument(..., help="Comparison trace ID or name."),
    db: Path = DB_OPTION,
) -> None:
    """Compare two traces step-by-step and show PromptDriftDiff reports."""
    store = TraceStore(db)
    try:
        meta_a, steps_a = store.get_trace(trace_a)
        meta_b, steps_b = store.get_trace(trace_b)
    except TraceNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()

    console.print(
        f"Comparing [cyan]{meta_a.name}[/cyan] ({meta_a.trace_id}, {len(steps_a)} steps) "
        f"vs [magenta]{meta_b.name}[/magenta] ({meta_b.trace_id}, {len(steps_b)} steps)"
    )

    max_len = max(len(steps_a), len(steps_b))
    diffs_found = 0
    for idx in range(max_len):
        if idx >= len(steps_a):
            console.print(
                f"[green]+ Step {idx} added in {meta_b.trace_id}: "
                f"{steps_b[idx].url or steps_b[idx].tool_name}[/green]"
            )
            diffs_found += 1
            continue
        if idx >= len(steps_b):
            console.print(
                f"[red]- Step {idx} removed from {meta_b.trace_id}: "
                f"{steps_a[idx].url or steps_a[idx].tool_name}[/red]"
            )
            diffs_found += 1
            continue

        sa, sb = steps_a[idx], steps_b[idx]
        if sa.request_hash == sb.request_hash:
            console.print(f"[dim]= Step {idx}: identical ({sa.request_hash[:12]})[/dim]")
        else:
            diffs_found += 1
            drift = build_prompt_drift_diff(
                step_index=idx,
                expected_step=sa,
                actual_hash=sb.request_hash,
                actual_canonical=sb.canonical_text,
                matched_by="diff",
            )
            console.print(Panel(drift.format_report(), title=f"Drift at Step {idx}", border_style="yellow"))

    if diffs_found == 0:
        console.print("[green]No step drift detected between traces.[/green]")


@app.command("export")
def export_trace(
    trace: str = typer.Argument(..., help="Trace ID or name."),
    output: Path = typer.Option(..., "--output", "-o", help="Destination JSON cassette path."),
    db: Path = DB_OPTION,
) -> None:
    """Export a trace from SQLite to a portable JSON cassette file."""
    store = TraceStore(db)
    try:
        dest = store.export_json(trace, output)
        console.print(f"[green]Exported trace '{trace}' to {dest}[/green]")
    except TraceNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()


@app.command("import")
def import_trace(
    cassette: Path = typer.Argument(..., help="JSON cassette file to import."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Replace if trace_id already exists."),
    db: Path = DB_OPTION,
) -> None:
    """Import a portable JSON cassette file into SQLite."""
    store = TraceStore(db)
    try:
        meta = store.import_json(cassette, overwrite=overwrite)
        console.print(
            f"[green]Imported trace '{meta.name}' ({meta.trace_id}) with {meta.total_steps} steps.[/green]"
        )
    except Exception as exc:
        console.print(f"[red]Import failed: {exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()


@app.command("delete")
def delete_trace(
    trace: str = typer.Argument(..., help="Trace ID or name to delete."),
    db: Path = DB_OPTION,
) -> None:
    """Delete a trace from SQLite."""
    store = TraceStore(db)
    try:
        deleted = store.delete_trace(trace)
    finally:
        store.close()
    if deleted:
        console.print(f"[green]Deleted trace '{trace}'.[/green]")
    else:
        console.print(f"[yellow]Trace '{trace}' not found.[/yellow]")
        raise typer.Exit(code=1)


@app.command("report")
def report_trace(
    trace: str = typer.Argument(..., help="Trace ID or name to analyze."),
    db: Path = DB_OPTION,
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON report."),
) -> None:
    """Print detailed token, cost, provider, and safety analytics for a trace."""
    store = TraceStore(db)
    try:
        meta, steps = store.get_trace(trace)
    except TraceNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()

    report = analyze_trace(meta, steps)
    if as_json:
        typer.echo(report.model_dump_json(indent=2))
        return

    console.print(
        Panel(
            f"Trace: [cyan]{report.name}[/cyan] ({report.trace_id})\n"
            f"Steps: {report.total_steps} (LLM={report.llm_steps}, Tools={report.tool_steps}, "
            f"Checkpoints={report.checkpoint_steps}, SideEffects={report.side_effect_tools})\n"
            f"Tokens (in/out): {report.total_tokens_in}/{report.total_tokens_out} | "
            f"Cost: [green]${report.total_cost_usd:.5f}[/green]\n"
            f"Providers: {report.providers or {'none': 0}}\n"
            f"Redactions: {report.total_redactions} | Serialization Warnings: {report.total_warnings}",
            title="AgentVCR Trace Report",
        )
    )


@app.command("verify")
def verify_trace(
    trace: str = typer.Argument(..., help="Trace ID or name to audit."),
    strict_warnings: bool = typer.Option(
        False, "--strict-warnings", help="Exit non-zero if serialization warnings exist."
    ),
    db: Path = DB_OPTION,
) -> None:
    """Audit a trace for contiguous step indices, valid hashes, and optional warning checks."""
    store = TraceStore(db)
    try:
        meta, steps = store.get_trace(trace)
    except TraceNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()

    issues: list[str] = []
    for expected_idx, step in enumerate(steps):
        if step.step_index != expected_idx:
            issues.append(f"Expected step_index {expected_idx}, found {step.step_index}")
        if not step.request_hash:
            issues.append(f"Missing request_hash at step {step.step_index}")
        if strict_warnings and step.serialization_warnings:
            issues.append(
                f"Serialization warnings at step {step.step_index}: {step.serialization_warnings}"
            )

    if issues:
        for msg in issues:
            console.print(f"[red]FAIL:[/red] {msg}")
        raise typer.Exit(code=1)

    console.print(f"[green]OK:[/green] Trace '{meta.name}' ({len(steps)} steps) passed integrity audit.")


@app.command("html")
def html_timeline(
    trace: str = typer.Argument(..., help="Trace ID or name to render."),
    output: Path = typer.Option("trace_timeline.html", "--output", "-o", help="Output HTML file."),
    db: Path = DB_OPTION,
) -> None:
    """Render a standalone interactive HTML Time-Travel timeline report for a trace."""
    store = TraceStore(db)
    try:
        meta, steps = store.get_trace(trace)
    except TraceNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()

    dest = write_trace_html(meta, steps, output)
    console.print(f"[green]Rendered HTML timeline for '{meta.name}' to {dest}[/green]")


@app.command("studio")
def launch_studio(
    db: Path = DB_OPTION,
    host: str = typer.Option("127.0.0.1", "--host", help="Host interface to bind."),
    port: int = typer.Option(8765, "--port", help="Port for AgentVCR Time-Travel Studio."),
) -> None:
    """Launch the FastAPI Time-Travel Studio web inspector."""
    try:
        import uvicorn
    except ImportError as exc:
        console.print("[red]uvicorn is required to launch Studio (`pip install agentvcr[studio]`).[/red]")
        raise typer.Exit(code=1) from exc

    from agentvcr.studio import create_studio_app

    studio_app = create_studio_app(db_path=db)
    console.print(f"[cyan]Starting AgentVCR Studio at http://{host}:{port}[/cyan]")
    uvicorn.run(studio_app, host=host, port=port)


@app.command("scan")
def scan_command(
    target: str = typer.Argument(..., help="JSON cassette file path OR trace ID/name in DB."),
    no_pii: bool = typer.Option(False, "--no-pii", help="Only scan for secrets, ignore PII."),
    db: Path = DB_OPTION,
) -> None:
    """Audit a cassette file or DB trace for unredacted secrets, headers, or PII."""
    target_path = Path(target)
    if target_path.exists() and target_path.is_file():
        report = scan_cassette_file(target_path, check_pii=not no_pii)
    else:
        store = TraceStore(db)
        try:
            meta, steps = store.get_trace(target)
        except TraceNotFoundError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc
        finally:
            store.close()
        report = scan_trace(meta, steps, check_pii=not no_pii)

    if report.passed:
        console.print(
            f"[green]CLEAN:[/green] Scanned {report.steps_scanned} steps in '{report.target}' with 0 findings."
        )
        return

    for f in report.findings:
        console.print(
            f"[red]LEAK[/red] step={f.step_index} [{f.category}] at {f.location} ({f.preview})"
        )
    raise typer.Exit(code=1)


@app.command("pack")
def pack_cassette(
    src: Path = typer.Argument(..., help="Input .json cassette file."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Destination .vcr.gz path."),
) -> None:
    """Compress a JSON cassette into a checksummed .vcr.gz archive."""
    meta, steps, _ = read_cassette(src, verify_checksum=True)
    dest = output or src.with_suffix(".vcr.gz")
    write_cassette(meta, steps, dest)
    console.print(f"[green]Packed '{src}' -> '{dest}'[/green]")


@app.command("unpack")
def unpack_cassette(
    src: Path = typer.Argument(..., help="Input .vcr.gz cassette archive."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Destination .json path."),
) -> None:
    """Decompress and verify checksum of a .vcr.gz cassette into JSON."""
    meta, steps, _ = read_cassette(src, verify_checksum=True)
    dest = output or Path(str(src).removesuffix(".vcr.gz").removesuffix(".gz") + ".json")
    write_cassette(meta, steps, dest)
    console.print(f"[green]Unpacked '{src}' -> '{dest}'[/green]")


@app.command("verify-checksum")
def verify_checksum_cmd(
    cassette: Path = typer.Argument(..., help="Path to .json or .vcr.gz cassette."),
) -> None:
    """Verify the SHA-256 integrity checksum and schema version of a cassette."""
    try:
        meta, steps, bundle = read_cassette(cassette, verify_checksum=True)
    except Exception as exc:
        console.print(f"[red]FAILED:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        f"[green]VALID:[/green] '{meta.name}' ({len(steps)} steps, schema v{bundle.get('schema_version')})"
    )


@app.command("scorecard")
def scorecard_cmd(
    baseline: str = typer.Argument(..., help="Baseline trace ID or name."),
    candidate: str = typer.Argument(..., help="Candidate trace ID or name."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Optional Markdown file output."),
    db: Path = DB_OPTION,
) -> None:
    """Generate a GitHub PR-ready Markdown regression scorecard comparing two traces."""
    store = TraceStore(db)
    try:
        md = render_pr_scorecard(store, baseline, candidate)
    except TraceNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(md, encoding="utf-8")
        console.print(f"[green]Wrote PR scorecard to {output}[/green]")
    else:
        typer.echo(md)


@app.command("proxy")
def launch_proxy(
    trace: str = typer.Argument(..., help="Trace ID or name to serve over HTTP."),
    host: str = typer.Option("127.0.0.1", "--host", help="Host interface to bind."),
    port: int = typer.Option(8787, "--port", help="Port for replay proxy server."),
    match_mode: MatchMode = typer.Option(MatchMode.HYBRID, "--match", help="Replay matching mode."),
    db: Path = DB_OPTION,
) -> None:
    """Start a local HTTP replay proxy for non-Python agents (Node, Go, curl)."""
    try:
        import uvicorn
    except ImportError as exc:
        console.print("[red]uvicorn is required to launch Proxy (`pip install agentvcr[studio]`).[/red]")
        raise typer.Exit(code=1) from exc

    from agentvcr.proxy import create_proxy_app

    proxy_app = create_proxy_app(db_path=db, trace_id_or_name=trace, match_mode=match_mode)
    console.print(f"[cyan]Serving replay proxy for '{trace}' at http://{host}:{port}[/cyan]")
    uvicorn.run(proxy_app, host=host, port=port)


@app.command("audit-all")
def audit_all_cmd(
    max_cost_usd: float | None = typer.Option(None, "--max-cost", help="Optional max USD cost per trace."),
    skip_security: bool = typer.Option(False, "--skip-security", help="Skip secret/PII scan."),
    db: Path = DB_OPTION,
) -> None:
    """Batch-audit all traces in SQLite for integrity, security, and cost budgets."""
    store = TraceStore(db)
    try:
        report = audit_all_traces(store, max_cost_usd=max_cost_usd, check_security=not skip_security)
    finally:
        store.close()

    table = Table(title=f"AgentVCR Batch Audit ({report.passed_traces}/{report.total_traces} passed)")
    table.add_column("Trace", style="cyan")
    table.add_column("Steps", justify="right")
    table.add_column("Cost ($)", justify="right")
    table.add_column("Status")
    table.add_column("Issues", style="yellow")

    for item in report.items:
        status = "[green]PASS[/green]" if item.passed else "[red]FAIL[/red]"
        table.add_row(
            item.name,
            str(item.steps),
            f"{item.cost_usd:.5f}",
            status,
            ", ".join(item.issues) or "-",
        )
    console.print(table)
    if not report.all_passed:
        raise typer.Exit(code=1)


@app.command("debug")
def debug_trace_cmd(
    trace: str = typer.Argument(..., help="Trace ID or name to step through."),
    step: int = typer.Option(0, "--step", "-s", help="Step index to jump to."),
    db: Path = DB_OPTION,
) -> None:
    """Inspect a specific step via TimeTravelDebugger and print replay jump metadata."""
    store = TraceStore(db)
    try:
        dbg = TimeTravelDebugger(store, trace)
        target_step = dbg.jump_to(step)
    except (TraceNotFoundError, IndexError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        store.close()

    console.print(
        Panel(
            f"Trace: [cyan]{dbg.meta.name}[/cyan] ({dbg.meta.trace_id})\n"
            f"Cursor: [bold]{dbg.cursor}/{dbg.total_steps - 1}[/bold] | "
            f"Type: {target_step.event_type.value} | "
            f"Target: {target_step.url or target_step.tool_name or target_step.checkpoint_name}\n"
            f"Hash: [dim]{target_step.request_hash[:16]}[/dim] | "
            f"Latency: {target_step.latency_ms:.1f}ms",
            title="Time-Travel Debugger",
        )
    )


@app.command("compact")
def compact_db_cmd(
    keep_latest: int | None = typer.Option(None, "--keep-latest", help="Prune traces beyond N newest."),
    older_than_days: float | None = typer.Option(None, "--older-than-days", help="Prune traces older than N days."),
    db: Path = DB_OPTION,
) -> None:
    """Prune old traces and VACUUM the SQLite trace store to reclaim disk space."""
    store = TraceStore(db)
    removed = 0
    try:
        if keep_latest is not None:
            removed += store.prune(keep_latest=keep_latest)
        if older_than_days is not None:
            removed += store.prune_older_than(days=older_than_days)
        res = store.compact()
    finally:
        store.close()

    console.print(
        f"[green]Compacted {db}:[/green] removed={removed} trace(s), "
        f"before={res['bytes_before']}B -> after={res['bytes_after']}B "
        f"(reclaimed {res['bytes_reclaimed']}B)"
    )


@app.command("dataset")
def export_dataset_cmd(
    output: Path = typer.Option("golden_dataset.jsonl", "--output", "-o", help="Output JSONL dataset path."),
    agent_name: str | None = typer.Option(None, "--agent", help="Filter by agent_name."),
    db: Path = DB_OPTION,
) -> None:
    """Export redacted LLM HTTP interactions as a JSONL golden eval/fine-tuning dataset."""
    store = TraceStore(db)
    try:
        dest, count = export_golden_jsonl(store, output, agent_name=agent_name)
    finally:
        store.close()
    console.print(f"[green]Exported {count} golden LLM examples to {dest}[/green]")


@app.command("stats")
def show_stats(db: Path = DB_OPTION) -> None:
    """Show aggregate trace counts, recorded API cost, and latency."""
    store = TraceStore(db)
    try:
        stats = store.get_stats()
    finally:
        store.close()

    console.print(
        Panel(
            f"Database: {stats['db_path']}\n"
            f"Total Traces: [cyan]{stats['trace_count']}[/cyan]\n"
            f"Total Recorded Steps: [cyan]{stats['total_steps']}[/cyan]\n"
            f"Total Recorded API Cost (saved per replay): [green]${stats['total_cost_usd']:.5f}[/green]\n"
            f"Total Recorded Latency: {stats['total_latency_ms']:.1f} ms",
            title="AgentVCR Stats",
        )
    )


@app.command("doctor")
def doctor(db: Path = DB_OPTION) -> None:
    """Verify environment dependencies and SQLite store readiness."""
    import httpx
    import opentelemetry
    import pydantic

    store = TraceStore(db)
    stats = store.get_stats()
    store.close()

    console.print(
        Panel(
            f"Python: {sys.version.split()[0]}\n"
            f"httpx: {httpx.__version__}\n"
            f"pydantic: {pydantic.__version__}\n"
            f"opentelemetry-api: {getattr(opentelemetry, '__version__', 'installed')}\n"
            f"SQLite store: [green]OK[/green] ({stats['db_path']}, {stats['trace_count']} traces)",
            title="AgentVCR Doctor",
        )
    )


if __name__ == "__main__":
    app()
