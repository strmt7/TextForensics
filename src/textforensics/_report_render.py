"""Standard-library rendering for portable forensic reports."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any


def _escape(value: object) -> str:
    """Escape a value for safe inclusion in HTML output."""
    if value is None:
        return ""
    return html.escape(str(value))


def _calibrated_value(
    observation: dict[str, Any], calibration_key: str
) -> tuple[int | float, str] | None:
    """Return a displayable probability together with its calibration identity."""
    value = observation.get("calibrated_ai_probability")
    cal_id = observation.get(calibration_key)
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0.0 <= value <= 1.0
        and isinstance(cal_id, str)
        and cal_id
    ):
        return value, cal_id
    return None


def _calibrated_display(consensus: dict[str, Any]) -> tuple[str, str]:
    """Format the ensemble probability and its calibration identity."""
    calibrated = _calibrated_value(consensus, "ensemble_calibration_id")
    if calibrated:
        value, cal_id = calibrated
        return f"{float(value) * 100:.1f}%", cal_id
    return "Not calibrated", "Not calibrated"


def _native_score_details(observation: dict[str, Any]) -> str:
    semantics = observation.get("score_semantics")
    direction = {
        "higher_means_ai": "Higher scores indicate more AI-like patterns",
        "lower_means_ai": "Lower scores indicate more AI-like patterns",
        "unknown": "Score direction unknown",
        "not_applicable": "Score direction unavailable",
    }.get(str(observation.get("native_score_direction", "")))
    declared_range = observation.get("score_range")
    details = [semantics, direction]
    if (
        isinstance(declared_range, (list, tuple))
        and len(declared_range) == 2
        and all(type(value) in (int, float) for value in declared_range)
    ):
        minimum, maximum = declared_range
        details.append(f"Declared range {minimum} to {maximum}")
    return "".join(f"<small>{_escape(detail)}</small>" for detail in details if detail)


def _trust_dimension_explanation(dimension: dict[str, Any]) -> str:
    notes = []
    for field, label in (("evidence_refs", "Evidence references"), ("limitations", "Limitations")):
        values = dimension.get(field)
        if not isinstance(values, list):
            continue
        items = []
        for value in values:
            if isinstance(value, str) and value:
                escaped = _escape(value)
                items.append(
                    f"<li><code>{escaped}</code></li>"
                    if field == "evidence_refs"
                    else f"<li>{escaped}</li>"
                )
        if items:
            notes.append(f"<dt>{label}</dt><dd><ul>{''.join(items)}</ul></dd>")
    reason = _escape(dimension.get("reason", ""))
    return f'{reason}<dl class="trust-notes">{"".join(notes)}</dl>' if notes else reason


def load_saved_bundle(path: Path) -> dict[str, Any]:
    """Load the fields needed to render a saved forensic bundle."""
    from .probe_metrics import strict_json_loads
    from .schema import validate_bundle_trust_map_pair

    data = strict_json_loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("A saved forensic bundle must be a JSON object.")

    for field in ("input", "consensus", "trust_map"):
        if not isinstance(data.get(field), dict):
            raise ValueError(f"Saved bundle {field} must be an object.")
    trust_map = data["trust_map"]
    bundle_schema, trust_map_schema = data.get("schema"), trust_map.get("schema")
    if not isinstance(bundle_schema, str) or not isinstance(trust_map_schema, str):
        raise ValueError("A saved bundle requires forensic-bundle and Trust Map schema names.")
    if errors := validate_bundle_trust_map_pair(bundle_schema, trust_map_schema):
        raise ValueError(errors[0])

    content_hash = data.get("content_sha256")
    if not isinstance(content_hash, str) or re.fullmatch(r"[a-fA-F0-9]{64}", content_hash) is None:
        raise ValueError("Saved bundle content_sha256 must be a SHA-256 digest.")
    if not isinstance(data["consensus"].get("verdict"), str):
        raise ValueError("Saved bundle consensus verdict must be a string.")

    for field, rows in (
        ("detector_results", data.get("detector_results", [])),
        ("detector_failures", data.get("detector_failures", [])),
        ("trust_map.dimensions", trust_map.get("dimensions", [])),
    ):
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"Saved bundle {field} must be a list of objects.")
    limitations = data.get("limitations", [])
    if not isinstance(limitations, list) or any(not isinstance(item, str) for item in limitations):
        raise ValueError("Saved bundle limitations must be a list of strings.")
    return data


def render_html_report(data: dict[str, Any]) -> str:
    """Render a standalone HTML view of a forensic bundle."""
    generated_at = data.get("generated_at_utc") or "N/A"
    consensus = data.get("consensus", {})
    verdict = consensus.get("verdict", "unknown")
    verdict_labels = {
        "ai_like": "AI-like",
        "human_like": "Human-like",
        "abstain": "Abstain",
        "insufficient_evidence": "Insufficient Evidence",
        "mixed": "Mixed",
    }
    verdict_text = verdict_labels.get(verdict, verdict)
    prob_str, cal_id_str = _calibrated_display(consensus)

    trust_map = data.get("trust_map", {})
    trust_overall = trust_map.get("overall", "unknown")
    dims = trust_map.get("dimensions", [])

    inp = data.get("input", {})

    observations = data.get("detector_results", [])
    detector_rows = []
    for d in observations:
        probability, calibration_id = _calibrated_value(d, "calibration_id") or (
            "Not calibrated",
            "",
        )
        execution = {"local": "Local execution", "remote": "Remote execution"}.get(
            str(d.get("execution", ""))
        )
        execution_html = f'<small class="execution">{execution}</small>' if execution else ""
        detector_rows.append(
            f"""<tr>
            <td>{_escape(d.get("detector_id", ""))}</td>
            <td>{_escape(d.get("detector_version", ""))}{execution_html}</td>
            <td>{_escape(d.get("detector_family", ""))}</td>
            <td>{_escape(d.get("score", ""))}{_native_score_details(d)}</td>
            <td>{_escape(d.get("verdict", ""))}</td>
            <td>{_escape(probability)}<small>{_escape(calibration_id)}</small></td>
        </tr>"""
        )
    failure_items = "".join(
        f"<li>{_escape(failure.get('detector_id', ''))} "
        f"({_escape(failure.get('detector_version', ''))})"
        f" &middot; {_escape(failure.get('error_type', ''))}</li>"
        for failure in (data.get("detector_failures") or [])
    )
    failures_html = f"<h2>Detector Failures</h2><ul>{failure_items}</ul>" if failure_items else ""

    trust_dims_html = "".join(
        f"""<tr>
            <td>{_escape(dim.get("dimension", ""))}</td>
            <td class="trust-state">{_escape(dim.get("state", ""))}</td>
            <td>{_trust_dimension_explanation(dim)}</td>
        </tr>"""
        for dim in dims
    )

    warnings: list[str] = []
    for row in (consensus, *observations):
        values = row.get("warnings")
        if isinstance(values, list):
            warnings.extend(value for value in values if isinstance(value, str) and value)
    warnings.extend(data.get("limitations") or [])
    escaped_warnings = dict.fromkeys(_escape(warning) for warning in warnings)
    warning_items = "".join(f"<li>{warning}</li>" for warning in escaped_warnings)

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TextForensics Report — {_escape(generated_at)}</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 900px; margin: 2rem auto; padding: 0 1rem; color: #1a1a1a; line-height: 1.5; }}
h1 {{ border-bottom: 2px solid #333; padding-bottom: 0.5rem; }}
h2 {{ margin-top: 2rem; color: #444; }}
.table-scroll {{ overflow-x: auto; margin: 1rem 0; }}
.table-scroll:focus-visible {{ outline: 2px solid #1d4ed8; outline-offset: 3px; }}
table {{ border-collapse: collapse; width: 100%; min-width: 24rem; }}
.detector-results table {{ min-width: 42rem; }}
th, td {{ border: 1px solid #ccc; padding: 8px 12px; text-align: left; vertical-align: top; }}
th {{ background: #f5f5f5; }}
td {{ overflow-wrap: anywhere; }}
td small {{ display: block; color: #555; }}
.execution {{ white-space: nowrap; }}
.trust-state {{ min-width: 6.5rem; }}
.trust-notes {{ margin: 0.4rem 0 0; font-size: 0.9em; }}
.trust-notes dt {{ font-weight: 600; }}
.trust-notes dd {{ margin: 0 0 0.3rem; }}
.trust-notes ul {{ margin: 0; padding-inline-start: 1.25rem; }}
.verdict {{ font-size: 1.5rem; font-weight: bold; padding: 0.5rem 1rem; border-radius: 6px; display: inline-block; }}
.verdict-ai_like {{ background: #fee2e2; color: #991b1b; }}
.verdict-human_like {{ background: #dcfce7; color: #166534; }}
.verdict-abstain, .verdict-insufficient_evidence {{ background: #fef3c7; color: #92400e; }}
.meta {{ margin: 1rem 0; color: #555; }}
.meta dt {{ font-weight: 600; }}
.meta dd {{ margin: 0 0 0.5rem; overflow-wrap: anywhere; }}
@media print {{
    body {{ margin: 0; max-width: none; padding: 0; }}
    h2 {{ break-after: avoid; }}
    .table-scroll {{ overflow: visible; }}
    .table-scroll table {{ min-width: 0; font-size: 10pt; }}
    th, td {{ padding: 5px 7px; }}
    tr {{ break-inside: avoid; }}
}}
</style></head><body>
<main>
<h1>TextForensics — Forensic Bundle Report</h1>
<dl class="meta">
<dt>Generated</dt><dd>{_escape(generated_at)}</dd>
<dt>Input SHA-256</dt><dd><code>{_escape(data.get("content_sha256"))}</code></dd>
</dl>

<h2>Consensus Verdict</h2>
<div class="verdict verdict-{_escape(verdict)}">{_escape(verdict_text)}</div>
<p>AI Probability: {_escape(prob_str)} &middot; Ensemble Calibration: {_escape(cal_id_str)} &middot; Independent Families: {_escape(consensus.get("independent_families", "N/A"))}</p>

<h2>Input Statistics</h2>
<p>Words: {_escape(inp.get("word_count", "N/A"))} &middot; Sentences: {_escape(inp.get("sentence_count", "N/A"))} &middot; Paragraphs: {_escape(inp.get("paragraph_count", "N/A"))}</p>

<h2>Detector Results</h2>
<div class="table-scroll detector-results" role="region" aria-label="Detector Results" tabindex="0">
<table><thead><tr><th scope="col">Detector</th><th scope="col">Version</th><th scope="col">Family</th><th scope="col">Native score</th><th scope="col">Verdict</th><th scope="col">Calibrated probability</th></tr></thead>
<tbody>{"".join(detector_rows)}</tbody></table>
</div>
{failures_html}

<h2>Trust Map</h2>
<p>Overall: {_escape(trust_overall)}</p>
<div class="table-scroll" role="region" aria-label="Trust Map" tabindex="0">
<table><thead><tr><th scope="col">Dimension</th><th scope="col">State</th><th scope="col">Reason</th></tr></thead>
<tbody>{trust_dims_html}</tbody></table>
</div>

<h2>Warnings &amp; Limitations</h2>
<ul>{warning_items}</ul>
</main>

</body></html>"""
