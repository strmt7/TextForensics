from __future__ import annotations

from typing import Any

from ._report_render import _input_description, _text_items

try:
    from rich.console import Console
    from rich.markup import escape
    from rich.panel import Panel
    from rich.progress import (
        BarColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
    )
    from rich.table import Table
    from rich.text import Text
    from rich.tree import Tree

    HAS_RICH = True
except ImportError:
    HAS_RICH = False

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _console() -> Any:
    """Return a Rich Console that writes to stdout."""
    if HAS_RICH:
        return Console()
    return None


def _state_style(state: str) -> str:
    """Map a Trust Map state to a Rich style string."""
    mapping = {
        "supported": "green",
        "partial": "yellow",
        "unknown": "blue",
        "out_of_scope": "red",
    }
    return mapping.get(state, "default")


def _verdict_style(verdict: str) -> str:
    """Map a verdict string to a Rich style."""
    mapping = {
        "ai_like": "red",
        "machine_like": "red",
        "machine_like_patterns": "red",
        "human_like": "green",
        "human_like_patterns": "green",
        "abstain": "yellow",
        "unknown": "blue",
    }
    return mapping.get(verdict, "default")


# ---------------------------------------------------------------------------
# Public API — graceful no-op when Rich is not installed
# ---------------------------------------------------------------------------


def print_scan_results(
    results: Any,
    console: Any = None,
) -> None:
    """Print scan results as a Rich table.

    Args:
        results: Analysis result or its dictionary with verdict, score,
            diagnostic reliability, analyzer details, and warnings.
        console: Optional Rich console. Defaults to standard output.
    """
    if not HAS_RICH:
        return None

    c = console or _console()

    # Normalise input to dict
    if hasattr(results, "to_dict"):
        data = results.to_dict()
    elif isinstance(results, dict):
        data = results
    else:
        return None

    # Top-level summary panel
    verdict = data.get("verdict", "unknown")
    score = data.get("score", 0.0)
    diagnostic_reliability = data.get("diagnostic_reliability", data.get("confidence", 0.0))
    disagreement = data.get("disagreement", 0.0)
    robustness = data.get("robustness_stability", 0.0)
    words = data.get("word_count", 0)

    verdict_style = _verdict_style(verdict)
    # IF-18: verdict is report data, not trusted markup — escape it
    # before interpolating into the styled summary string.
    summary_text = (
        f"[bold]Verdict:[/] [{verdict_style}]{escape(str(verdict))}[/{verdict_style}]\n"
        f"[bold]Pattern score:[/] {score:.1%}\n"
        f"[bold]Diagnostic reliability:[/] {diagnostic_reliability:.1%}\n"
        f"[bold]Analyzer disagreement:[/] {disagreement:.1%}\n"
        f"[bold]Robustness stability:[/] {robustness:.1%}\n"
        f"[bold]Words:[/] {escape(str(words))}"
    )
    c.print(Panel(summary_text, title="TextForensics Scan", border_style="blue"))

    # Analyzer table
    analyzers = data.get("analyzers", [])
    if analyzers:
        table = Table(title="Analyzer Details", show_header=True, header_style="bold magenta")
        table.add_column("Detector", style="cyan", no_wrap=True)
        table.add_column("Pattern score", justify="right")
        table.add_column("Verdict")
        table.add_column("Diagnostic reliability", justify="right")

        for item in analyzers:
            name = (
                item.get("name", item.get("detector_id", "unknown"))
                if isinstance(item, dict)
                else getattr(item, "name", "unknown")
            )
            s = item.get("score", 0.0) if isinstance(item, dict) else getattr(item, "score", 0.0)
            v = (
                item.get("verdict", "-")
                if isinstance(item, dict)
                else getattr(item, "verdict", "-")
            )
            reliability = (
                item.get("reliability", item.get("confidence", 0.0))
                if isinstance(item, dict)
                else getattr(item, "reliability", getattr(item, "confidence", 0.0))
            )

            verdict_style = _verdict_style(v)
            # IF-18: table cells render markup by default, so detector
            # names/verdicts (report data) are passed as literal Text.
            table.add_row(
                Text(str(name)),
                f"{s:.1%}",
                Text(str(v), style=verdict_style),
                f"{reliability:.1%}",
            )
        c.print(table)

    # Warnings
    warnings = data.get("warnings", [])
    if warnings:
        c.print("\n[bold yellow]Warnings:[/]")
        for w in warnings:
            # IF-18: warning text is report data, rendered literally.
            c.print(Text(f"  - {w}", style="yellow"))


def print_report_summary(
    report: Any,
    console: Any = None,
) -> None:
    """Print a summary of a forensic bundle when Rich is installed.

    Args:
        report: Forensic bundle or its serialized dictionary.
        console: Optional Rich console. Defaults to standard output.
    """
    if not HAS_RICH:
        return None

    c = console or _console()

    if hasattr(report, "to_dict"):
        data = report.to_dict()
    elif isinstance(report, dict):
        data = report
    else:
        return None

    # Content hash & input info
    content_hash = data.get("content_sha256", "unknown")[:16] + "…"
    input_info = data.get("input", {})
    word_count = input_info.get("word_count", "-") if isinstance(input_info, dict) else "-"

    # Overall trust
    trust_map = data.get("trust_map", {})
    overall = trust_map.get("overall", "unknown") if isinstance(trust_map, dict) else "unknown"

    # IF-18: every interpolated value below is report data, escaped
    # before it meets the trusted markup tags.
    summary = (
        f"[bold]Content SHA-256:[/] {escape(str(content_hash))}\n"
        f"[bold]Word count:[/] {escape(str(word_count))}\n"
        f"[bold]Trust Map overall:[/] [bold]{escape(str(overall))}[/]"
    )
    for label, value in _input_description(data):
        summary += f"\n[bold]{label}:[/] {escape(value)}"
    legacy = data.get("legacy")
    integrity = data.get("verdict_integrity")
    if integrity is None and isinstance(legacy, dict):
        integrity = legacy.get("verdict_integrity")
    if isinstance(integrity, dict):
        grade = integrity.get("grade")
        score = integrity.get("score")
        if isinstance(grade, str) and type(score) in (int, float):
            summary += (
                f"\n[bold]Legacy integrity grade:[/] [bold]{escape(grade)}[/] (score {score:.2f})"
            )
    c.print(
        Panel(
            summary,
            title="Forensic Report Summary",
            border_style="blue",
        )
    )

    # Trust Map dimensions
    print_trust_map(trust_map, console=c)

    # Consensus panel
    consensus = data.get("consensus", {})
    if consensus:
        verdict = str(consensus.get("verdict", "unknown"))
        agreement = consensus.get("family_agreement")
        agreement_text = "Unavailable" if agreement is None else str(agreement)
        families = consensus.get("independent_families", consensus.get("family_count", "-"))
        consensus_lines = [
            f"[bold]Verdict:[/] {escape(verdict)}",
            f"[bold]Independent families:[/] {escape(str(families))}",
        ]
        if (voting_families := consensus.get("voting_families")) is not None:
            consensus_lines.append(f"[bold]Voting families:[/] {escape(str(voting_families))}")
        consensus_lines.append(f"[bold]Family agreement:[/] {escape(agreement_text)}")
        consensus_lines.extend(
            f"[yellow]{escape(str(warning))}[/]" for warning in consensus.get("warnings") or ()
        )
        c.print(
            Panel(
                "\n".join(consensus_lines),
                title="Consensus",
                border_style=_verdict_style(verdict),
            )
        )

    # Provenance panel
    provenance = data.get("provenance")
    if provenance:
        prov_valid = provenance.get("valid", "-")
        c.print(
            Panel(
                f"[bold]Ledger valid:[/] {escape(str(prov_valid))}",
                title="Provenance",
                border_style="cyan",
            )
        )

    # Limitations
    limitations = data.get("limitations", [])
    if limitations:
        c.print("\n[bold red]Limitations:[/]")
        for lim in limitations:
            c.print(Text(f"  - {lim}", style="dim"))


def print_case_summary(
    case: Any,
    console: Any = None,
) -> None:
    """Print a case file summary as a Rich tree.

    Args:
        case: Serialized case file with its bundle and evidence.
            Every recorded nonempty limitation is displayed in full.
        console: Optional Rich console. Defaults to standard output.
    """
    if not HAS_RICH:
        return None

    c = console or _console()

    if not isinstance(case, dict):
        return None

    case_hash = case.get("case_sha256", "unknown")[:16] + "…"
    schema = case.get("schema", "unknown")
    tool = case.get("tool", {})
    tool_name = tool.get("name", "?") if isinstance(tool, dict) else "?"
    tool_version = tool.get("version", "?") if isinstance(tool, dict) else "?"

    # IF-18: Tree nodes render markup, so every value from the case
    # file is escaped before it meets the trusted markup tags.
    root = Tree(f"[bold cyan]Case File[/] ({escape(str(schema))})")
    root.add(f"[dim]SHA-256:[/] {escape(str(case_hash))}")
    root.add(f"[dim]Tool:[/] {escape(str(tool_name))} v{escape(str(tool_version))}")

    # Forensic bundle
    bundle = case.get("forensic_bundle", {})
    if isinstance(bundle, dict):
        bundle_node = root.add("[bold blue]forensic_bundle[/]")
        content_hash = bundle.get("content_sha256", "?")[:12] + "…"
        bundle_node.add(f"[dim]content_sha256:[/] {escape(str(content_hash))}")

        # Detector results
        det_results = bundle.get("detector_results", [])
        if det_results:
            dr_node = bundle_node.add(f"[bold]detector_results[/] ({len(det_results)})")
            for dr in det_results:
                if isinstance(dr, dict):
                    det_id = dr.get("detector_id", "unknown")
                    dr_node.add(
                        f"[cyan]{escape(str(det_id))}[/] → {escape(str(dr.get('verdict', '?')))}"
                    )

        # Detector failures
        det_failures = bundle.get("detector_failures", [])
        if det_failures:
            df_node = bundle_node.add(f"[bold red]detector_failures[/] ({len(det_failures)})")
            for df in det_failures:
                if isinstance(df, dict):
                    df_node.add(
                        f"[red]{escape(str(df.get('detector_id', '?')))}[/] "
                        f"({escape(str(df.get('error_type', '?')))})"
                    )

        # Trust map
        tm = bundle.get("trust_map", {})
        if isinstance(tm, dict):
            tm_node = bundle_node.add("[bold green]trust_map[/]")
            overall = tm.get("overall", "?")
            tm_node.add(f"[dim]overall:[/] [bold]{escape(str(overall))}[/]")

        # Provenance
        prov = bundle.get("provenance")
        if prov:
            prov_node = bundle_node.add("[bold yellow]provenance[/]")
            prov_node.add(f"[dim]valid:[/] {escape(str(prov.get('valid', '?')))}")

        # Limitations
        lims = _text_items(bundle, "limitations")
        if lims:
            lim_node = bundle_node.add("[bold red]limitations[/]")
            for lim in lims:
                lim_node.add(f"[dim]{escape(lim)}[/]")

    c.print(root)


def print_trust_map(
    trust_map: Any,
    console: Any = None,
) -> None:
    """Print Trust Map states, reasons, and recorded notes as a Rich table.

    Args:
        trust_map: Trust Map object or its dictionary with dimensions.
        console: Optional Rich console. Defaults to standard output.
    """
    if not HAS_RICH:
        return None

    c = console or _console()

    if hasattr(trust_map, "to_dict"):
        data = trust_map.to_dict()
    elif isinstance(trust_map, dict):
        data = trust_map
    else:
        return None

    dimensions = data.get("dimensions", [])
    if not dimensions:
        return None

    table = Table(title="Trust Map", show_header=True, header_style="bold magenta")
    table.add_column("Dimension", style="cyan", no_wrap=True)
    table.add_column("State", style="yellow")
    table.add_column("Reason")

    for dim in dimensions:
        if isinstance(dim, dict):
            d_name = dim.get("dimension", "?")
            d_state = dim.get("state", "?")
            d_reason = dim.get("reason", "")
        else:
            d_name = getattr(dim, "dimension", "?")
            d_state = getattr(dim, "state", "?")
            d_reason = getattr(dim, "reason", "")

        explanation = Text(str(d_reason))
        if isinstance(dim, dict):
            for field, label in (
                ("evidence_refs", "Evidence references"),
                ("limitations", "Limitations"),
            ):
                if items := _text_items(dim, field):
                    explanation.append(f"\n{label}", style="bold")
                    for item in items:
                        explanation.append(f"\n  {item}")

        style = _state_style(d_state)
        # IF-18: table cells render markup by default, so dimension
        # names/states/reasons (report data) are literal Text.
        table.add_row(
            Text(str(d_name)),
            Text(str(d_state), style=style),
            explanation,
        )

    c.print(table)


def print_detector_health(
    health: Any,
    console: Any = None,
) -> None:
    """Print detector health status as a Rich table.

    Args:
        health: Adapter availability records from ``list_detector_health()``.
        console: Optional Rich console. Defaults to standard output.
    """
    if not HAS_RICH:
        return None

    c = console or _console()

    if not isinstance(health, list):
        return None

    table = Table(title="Detector Health", show_header=True, header_style="bold magenta")
    table.add_column("Entry Point", style="cyan", no_wrap=True)
    table.add_column("Status", style="yellow")
    table.add_column("Detector ID")
    table.add_column("Error")

    for item in health:
        if isinstance(item, dict):
            ep = item.get("entry_point", "?")
            status = item.get("status", "?")
            det_id = item.get("detector_id", "-") or "-"
            error = item.get("error_type", "") or ""
        else:
            ep = getattr(item, "entry_point", "?")
            status = getattr(item, "status", "?")
            det_id = getattr(item, "detector_id", "-") or "-"
            error = getattr(item, "error_type", "") or ""

        status_style = "green" if status == "ok" else "red"
        # IF-18: table cells render markup by default, so entry
        # points/statuses/IDs/errors (report data) are literal Text.
        table.add_row(
            Text(str(ep)),
            Text(str(status), style=status_style),
            Text(str(det_id)),
            Text(str(error)),
        )

    c.print(table)


def print_drift_report(report: dict[str, Any], console: Any = None) -> None:
    """Print the outcomes, paired sample counts, and limitations of a drift report.

    Args:
        report: Snapshot comparison with detector results and limitations.
        console: Optional Rich console. Defaults to standard output.
    """
    if not HAS_RICH:
        return

    c = console or _console()
    baseline = report["baseline_snapshot_id"] or "—"
    current = report["current_snapshot_id"] or "—"
    overall = report["overall"]
    status = overall["status"].replace("_", " ")
    c.print(Text(f"Drift Report · {baseline} → {current}", style="bold"))
    c.print(Text(f"{status} · {overall['detectors_compared']} detectors compared"))

    detectors = report["detectors"]
    if detectors:
        table = Table(header_style="bold")
        table.add_column("Detector")
        table.add_column("Status")
        table.add_column("Paired samples", justify="right")
        for detector in detectors:
            paired = str(detector["comparable_samples"])
            coverage = detector.get("probe_coverage")
            if coverage is not None:
                paired = f"{paired} / {coverage['corpus_samples']}"
            table.add_row(
                Text(detector["detector_id"]),
                Text(detector["status"].replace("_", " ")),
                paired,
            )
        c.print(table)
        for detector in detectors:
            coverage = detector.get("probe_coverage")
            if coverage is not None and (
                detector["comparable_samples"] < coverage["corpus_samples"]
                or coverage["baseline_failures"]
                or coverage["current_failures"]
            ):
                c.print(
                    Text(
                        f"{detector['detector_id']} recorded "
                        f"{coverage['baseline_observations']} → {coverage['current_observations']} observations "
                        f"and {coverage['baseline_failures']} → {coverage['current_failures']} failure events."
                    )
                )
            for finding in detector["findings"]:
                c.print(Text(f"{finding['severity'].capitalize()} · {detector['detector_id']}"))
                c.print(Text(finding["detail"]))

    for limitation in report["limitations"]:
        c.print(Text(limitation, style="dim"))


def print_diff(
    text1: str,
    text2: str,
    style: str = "side_by_side",
    console: Any = None,
) -> None:
    """Print a comparison of two texts.

    Args:
        text1: Original text.
        text2: Revised text.
        style: Comparison style accepted by ``localize.visual_diff()``.
        console: Optional Rich console. Defaults to standard output.

    Raises:
        ValueError: The comparison style is unsupported.

    The formatter writes to plain standard output when Rich is unavailable.
    """
    from .localize import _line_opcodes, visual_diff

    if not HAS_RICH:
        print(visual_diff(text1, text2, style=style))
        return None

    c = console or _console()

    if style != "side_by_side":
        # IF-18: the plain diff is user text, not markup — print it as
        # a literal Text renderable, never through markup parsing.
        c.print(Text(visual_diff(text1, text2, style=style)))
        return None

    # Side-by-side with Rich panel. IF-18: both texts are literal user
    # data, so every cell is a Text object (styled spans for changed
    # lines); no user string is ever interpolated into Rich markup.
    lines1 = text1.splitlines(keepends=False)
    lines2 = text2.splitlines(keepends=False)
    blocks = _line_opcodes(lines1, lines2)

    table = Table(
        title="Diff: Original → Modified",
        show_header=True,
        header_style="bold magenta",
        box=None,
        padding=(0, 1),
    )
    table.add_column("Line", style="dim", justify="right", no_wrap=True)
    table.add_column("Original", overflow="fold")
    table.add_column("Status", justify="center", no_wrap=True)
    table.add_column("Modified", overflow="fold")

    for tag, i1, i2, j1, j2 in blocks:
        left_lines = lines1[i1:i2]
        right_lines = lines2[j1:j2]

        if tag == "equal":
            for k in range(max(len(left_lines), len(right_lines))):
                left = left_lines[k] if k < len(left_lines) else ""
                right = right_lines[k] if k < len(right_lines) else ""
                table.add_row(
                    str(i1 + k + 1),
                    Text(left),
                    "  ",
                    Text(right),
                )
        elif tag == "replace":
            for k in range(max(len(left_lines), len(right_lines))):
                left = left_lines[k] if k < len(left_lines) else ""
                right = right_lines[k] if k < len(right_lines) else ""
                table.add_row(
                    str(i1 + k + 1),
                    Text(left, style="red") if left else "",
                    "~",
                    Text(right, style="green") if right else "",
                )
        elif tag == "delete":
            for k, line in enumerate(left_lines):
                table.add_row(
                    str(i1 + k + 1),
                    Text(line, style="red"),
                    "-",
                    "",
                )
        elif tag == "insert":
            for _, line in enumerate(right_lines):
                table.add_row(
                    "",
                    "",
                    "+",
                    Text(line, style="green"),
                )

    c.print(table)


def create_progress_bar() -> Any:
    """Create a Rich Progress instance for long operations.

    Returns:
        A terminal progress display, or None when Rich is unavailable.
    """
    if not HAS_RICH:
        return None

    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TimeElapsedColumn(),
    )


# ---------------------------------------------------------------------------
# Graceful import guard
# ---------------------------------------------------------------------------

__all__ = [
    "HAS_RICH",
    "print_scan_results",
    "print_report_summary",
    "print_case_summary",
    "print_trust_map",
    "print_detector_health",
    "print_diff",
    "create_progress_bar",
]
