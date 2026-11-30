#!/usr/bin/env python3
"""Verify or regenerate the hash-pinned tools lockfile for the CI grid.

The direct requirements come from requirements-tools-pinned.txt. Shared
dependencies use the main lockfile's versions, with the documented docutils
exception for the Sphinx documentation stack. Tools-only dependencies keep their existing locked
versions. A newly required dependency is selected for every environment that
needs it. An incompatible pin requires an explicit version change.

Usage:
    python scripts/generate_tools_lock.py [--check] [--output PATH]

Run with packaging installed. PyPI access is required for metadata and hashes.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

from generate_hashed_lock import (
    EXCLUDED,
    PIN_RE,
    derive_marker,
    fetch_hashes,
    grid_environments,
    normalize_name,
    parse_pinned,
    pypi_json,
    select_version,
)
from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

REPO_ROOT = Path(__file__).resolve().parent.parent
PINNED_FILE = REPO_ROOT / "requirements-tools-pinned.txt"
MAIN_PINNED_FILE = REPO_ROOT / "requirements-pinned.txt"
DEFAULT_OUTPUT = REPO_ROOT / "requirements-tools-hashed.txt"

# Sphinx 9.0.4 and sphinx-rtd-theme require docutils<0.23.
DROPPED_CONSTRAINTS = {"docutils"}


def _read_locked_pins(path: Path) -> dict[str, tuple[str, str, str | None]]:
    """Read the name, version and marker from each existing pin."""
    pins = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "--hash=")):
            continue
        match = PIN_RE.fullmatch(line.removesuffix("\\").rstrip())
        if not match:
            raise ValueError(f"{path}: invalid lockfile line {raw_line!r}")
        display_name, version, marker = match.groups()
        name = normalize_name(display_name)
        if name in pins:
            raise ValueError(f"{path}: duplicate pin for {name}")
        pins[name] = (display_name, version, marker)
    return pins


def _walk_grid(roots, versions, grid, fetch):
    """Follow active requirements, including requested extras, in each cell."""
    required_in: dict[str, set[str]] = defaultdict(set)
    missing_specs: dict[str, set[str]] = defaultdict(set)
    for label, env in grid:
        queue = [
            (Requirement(f"{name}=={version}"), "tools pins")
            for name, version, marker in roots
            if marker is None or Marker(marker).evaluate(env)
        ]
        seen: set[tuple[str, str]] = set()
        while queue:
            req, parent = queue.pop()
            name = normalize_name(req.name)
            if name in EXCLUDED:
                continue
            if req.url is not None:
                raise ValueError(f"{label}: {parent} requires a direct URL for {name}")
            required_in[name].add(label)
            version = versions.get(name)
            if version is None:
                missing_specs[name].add(str(req.specifier))
                continue
            if not req.specifier.contains(version, prereleases=True):
                raise ValueError(
                    f"{label}: {parent} requires {req}, but {name} is pinned to {version}"
                )
            for extra in {"", *req.extras}:
                key = (name, extra)
                if key in seen:
                    continue
                seen.add(key)
                info = fetch(name, version)["info"]
                requires_python = info.get("requires_python")
                if requires_python and env["python_full_version"] not in SpecifierSet(
                    requires_python
                ):
                    raise ValueError(
                        f"{label}: {name}=={version} requires Python {requires_python}"
                    )
                for value in info.get("requires_dist") or ():
                    dependency = Requirement(value)
                    if dependency.marker is None or dependency.marker.evaluate(
                        {**env, "extra": extra}
                    ):
                        queue.append((dependency, name))
    return required_in, missing_specs


def resolve_tools_pins(
    roots: list[tuple[str, str, str | None]],
    constraints: dict[str, str],
    locked: dict[str, tuple[str, str, str | None]],
    *,
    fetch=pypi_json,
) -> list[tuple[str, str, str | None]]:
    """Resolve the same exact versions across all supported environments."""
    versions = {name: version for name, (_display_name, version, _marker) in locked.items()}
    versions.update(constraints)
    for name, version, _marker in roots:
        if name in constraints and constraints[name] != version:
            raise ValueError(f"{name}=={version} conflicts with the main pin {constraints[name]}")
        versions[name] = version

    grid = grid_environments()
    for _ in range(10):
        required_in, missing_specs = _walk_grid(roots, versions, grid, fetch)
        if not missing_specs:
            break
        for name, specifiers in sorted(missing_specs.items()):
            versions[name] = select_version(name, specifiers, required_in[name], grid, fetch)
    else:
        raise ValueError("tools dependency closure did not converge after 10 rounds")

    # Keep an existing pin's broader scope when it covers all required cells.
    # Installing the complete lockfile makes each active pin a root, so
    # validate the retained markers and their dependencies together below.
    pins = []
    active_in = {}
    for name, required in sorted(required_in.items()):
        display_name, old_version, old_marker = locked.get(name, (name, "", None))
        old_cells = {
            label for label, env in grid if old_marker is None or Marker(old_marker).evaluate(env)
        }
        if versions[name] == old_version and required <= old_cells:
            marker, active_in[name] = old_marker, old_cells
        else:
            marker, active_in[name] = derive_marker(required, grid), required
        pins.append((name, versions[name], marker))

    installed_in, _missing = _walk_grid(pins, versions, grid, fetch)
    for name, cells in installed_in.items():
        uncovered = cells - active_in.get(name, set())
        if uncovered:
            raise ValueError(f"{name} has no tools pin on {', '.join(sorted(uncovered))}")
    return [
        (locked.get(name, (name, "", None))[0], version, marker) for name, version, marker in pins
    ]


def _render(pin_count: int, pins: list[tuple[str, str, str | None]]) -> str:
    lines = f"""# requirements-tools-hashed.txt — HASH-PINNED LOCKFILE (Scorecard Pinned-Dependencies)
# Generated from requirements-tools-pinned.txt via:
#   python scripts/generate_tools_lock.py
# The {pin_count} direct pins resolve to {len(pins)} packages across the Python 3.11–3.15
# and Linux/Windows/macOS grid. Each package includes every PyPI file hash.
# Run with --check to verify the committed lockfile without writing it.
#
# Shared versions match requirements-pinned.txt except docutils. The Sphinx
# documentation stack requires docutils<0.23. The build pins match both locks.
""".splitlines()
    lines.append("")
    for name, version, marker in pins:
        pin = f"{name}=={version}"
        if marker is not None:
            pin += f"; {marker}"
        hashes = fetch_hashes(name, version)
        lines.append(" \\\n".join([pin, *hashes]))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the lockfile without writing")
    parser.add_argument(
        "--output", type=Path, default=DEFAULT_OUTPUT, help="path to the tools lockfile"
    )
    args = parser.parse_args(argv)
    try:
        # A custom output can be generated without abandoning the repository's pins.
        existing = args.output if args.check or args.output.exists() else DEFAULT_OUTPUT
        locked = _read_locked_pins(existing) if existing.exists() or args.check else {}
        roots = parse_pinned(PINNED_FILE)
        constraints = {
            name: version
            for name, version, _marker in parse_pinned(MAIN_PINNED_FILE)
            if name not in DROPPED_CONSTRAINTS
        }
        pins = resolve_tools_pins(roots, constraints, locked)
        rendered = _render(len(roots), pins)
        if args.check:
            if args.output.read_text(encoding="utf-8") != rendered:
                raise ValueError(
                    f"{args.output} needs regeneration with python scripts/generate_tools_lock.py"
                )
            print(f"Tools pins cover every grid environment ({len(pins)} packages).")
        else:
            args.output.write_text(rendered, encoding="utf-8")
            print(f"Wrote {args.output} ({len(pins)} packages).")
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
