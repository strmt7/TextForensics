#!/usr/bin/env python3
"""Plan coordinate refreshes after documentation or formatting-only edits.

The read-only planner compares executable ASTs, validates the prior proof
entry and matches the same operator occurrence in the current source.
A proposed coordinate or fingerprint is not a new equivalence proof.
Review the report and run the normal mutation validation before updating
the baseline. Executable source changes require a fresh proof review.
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import run_mutation as mutation


def _executable_ast(source: str) -> str:
    """Compare source structure without locations and ordinary docstrings."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and ast.get_docstring(node, clean=False) is not None
        ):
            node.body.pop(0)
    return ast.dump(tree)


def plan_module_reanchors(
    before: str, after: str, entries: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Propose changed source coordinates for a documentation-only edit.

    Args:
        before: Source at the same revision as the recorded entries.
        after: Current source, with executable structure unchanged.
        entries: Prior baseline entries for this module only.

    Returns:
        Proposed changed fields indexed by proof ID. No reasons, proof
        categories, operator occurrences or identities are modified.

    Raises:
        ValueError: Executable source changed, a prior entry is invalid,
            or a matching operator occurrence cannot be established.
        SyntaxError: Either source cannot be parsed.
        ImportError: The installed mutation operator package is unavailable.
    """
    if _executable_ast(before) != _executable_ast(after):
        raise ValueError("Executable source changed; review and re-prove affected sites.")
    validated = mutation._validate_baseline_data({"version": 1, "equivalent": list(entries)})
    entries = validated["entries"]
    if len({entry["module"] for entry in entries}) > 1:
        raise ValueError("A module reanchor plan must use entries from one module.")
    original = mutation._ModuleContext(before, ast.parse(before))
    current = mutation._ModuleContext(after, ast.parse(after))
    proposals = []
    for entry in entries:
        valid, reason = mutation._validate_entry_in_context(entry, original)
        if not valid:
            raise ValueError(f"{entry['id']}: prior proof is invalid: {reason}")
        occurrence = entry["occurrence"]
        operator = entry["operator"]
        old_spans = original.mutation_spans(operator)
        new_spans = current.mutation_spans(operator)
        if len(old_spans) != len(new_spans):
            raise ValueError(f"{entry['id']}: operator occurrence count changed")
        old_span = old_spans[occurrence]
        new_span = new_spans[occurrence]
        if mutation._span_source_text(original.lines, *old_span) != mutation._span_source_text(
            current.lines, *new_span
        ):
            raise ValueError(f"{entry['id']}: source text at the operator changed")
        updated = {
            **entry,
            "start_pos": list(new_span[0]),
            "end_pos": list(new_span[1]),
        }
        if entry["kind"] in mutation.BASELINE_RUNTIME_KINDS:
            _, node = current.enclosing_function(*new_span[0])
            if node is None:
                node = current.enclosing_top_level(*new_span[0])
            if node is None:
                raise ValueError(f"{entry['id']}: could not establish the enclosing source")
            updated["source_fingerprint"] = current.fingerprint(node)
        valid, reason = mutation._validate_entry_in_context(updated, current)
        if not valid:
            raise ValueError(f"{entry['id']}: proposed coordinates are invalid: {reason}")
        changes = {
            name: {"before": entry[name], "after": updated[name]}
            for name in ("start_pos", "end_pos", "source_fingerprint")
            if name in updated and updated[name] != entry.get(name)
        }
        if changes:
            proposals.append({"id": entry["id"], "changes": changes})
    return proposals


def _git(root: Path, *args: str) -> str:
    """Read Git output from the selected repository."""
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout


def plan_checkout(root: Path, base: str, modules: Sequence[str]) -> dict[str, Any]:
    """Compare a checked-in mutation baseline to current module sources.

    Args:
        root: Project checkout containing the baseline and source files.
        base: Git revision from which to read the baseline and prior source.
        modules: Dotted TextForensics module names to inspect.

    Returns:
        A read-only plan with the resolved revision, entry counts and
        proposed coordinate or fingerprint changes. Review is required.

    Raises:
        ValueError: A module name or proof entry is invalid.
        OSError: A current source file cannot be read.
        subprocess.CalledProcessError: The selected Git source is unavailable.
        SyntaxError: Either source cannot be parsed.
    """
    if not modules:
        raise ValueError("At least one module is required.")
    revision = _git(root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    baseline = mutation._validate_baseline_data(
        tomllib.loads(_git(root, "show", f"{revision}:mutation-baseline.toml"))
    )
    reports = []
    for module in dict.fromkeys(modules):
        if not module.startswith("textforensics.") or not all(
            part.isidentifier() for part in module.split(".")
        ):
            raise ValueError(f"Invalid TextForensics module name: {module!r}")
        path = mutation.module_path(module, root)
        before = _git(root, "show", f"{revision}:{path.relative_to(root).as_posix()}")
        after = path.read_text(encoding="utf-8")
        entries = [entry for entry in baseline["entries"] if entry["module"] == module]
        try:
            proposals = plan_module_reanchors(before, after, entries)
        except ValueError as exc:
            raise ValueError(f"{module}: {exc}") from exc
        reports.append(
            {
                "module": module,
                "entries_checked": len(entries),
                "proposals": proposals,
            }
        )
    return {"base_revision": revision, "review_required": True, "modules": reports}


def main(argv: Sequence[str] | None = None) -> int:
    """Print a documentation-only reanchor plan without changing files.

    Args:
        argv: Command arguments; defaults to the current process arguments.

    Returns:
        Zero for a complete plan, or one when a plan cannot be established.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD", help="Revision containing the prior baseline")
    parser.add_argument(
        "--module", action="append", required=True, help="Dotted module name (repeatable)"
    )
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    try:
        report = plan_checkout(root, args.base, args.module)
    except (OSError, ValueError, SyntaxError, ImportError, subprocess.CalledProcessError) as exc:
        print(f"No reanchor plan: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
