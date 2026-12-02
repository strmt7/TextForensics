#!/usr/bin/env python3
"""Generate golden case and archive fixtures for deterministic testing.

Usage:
    python scripts/generate_golden.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from verify_bundle import GOLDEN_BUNDLE_NAME, GOLDEN_MANIFEST_NAME
from verify_golden import GOLDEN_CASE_NAME, case_fixture_bytes, generate_case_file

from textforensics.bundle import pack_bundle
from textforensics.casefile import verify_case_file

GOLDEN_DIR = Path(__file__).resolve().parent.parent / "tests" / "golden"


def main() -> int:
    """Write the current case, archive, and manifest."""
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    case = generate_case_file()
    check = verify_case_file(case)
    if not check["valid"]:
        print(f"ERROR: Generated file failed verification: {check['errors']}", file=sys.stderr)
        return 1

    case_path = GOLDEN_DIR / GOLDEN_CASE_NAME
    case_path.write_bytes(case_fixture_bytes(case))
    archive_path = GOLDEN_DIR / GOLDEN_BUNDLE_NAME
    manifest = pack_bundle(case_path, archive_path).to_dict()
    manifest["created_at"] = case["created_at_utc"]
    (GOLDEN_DIR / GOLDEN_MANIFEST_NAME).write_bytes(
        (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )
    print(f"Generated golden case and archive in {GOLDEN_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
