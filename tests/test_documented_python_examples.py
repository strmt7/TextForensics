"""Run the local Python examples published in the contributor and API guides."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ("docs/PYTHON_API.md", "CONTRIBUTING.md")
PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)


def _guide_examples() -> list[tuple[str, str]]:
    examples = []
    for guide in GUIDES:
        path = ROOT / guide
        if not path.is_file() and not (ROOT / ".git").exists():
            pytest.skip(
                "The Python guide tests require the source documentation.", allow_module_level=True
            )
        content = path.read_text(encoding="utf-8")
        blocks = tuple(PYTHON_BLOCK.finditer(content))
        assert blocks, f"No runnable Python examples found in {guide}"
        for block in blocks:
            line = content.count("\n", 0, block.start()) + 2
            examples.append((f"{guide}:{line}", block[1]))
    return examples


EXAMPLES = _guide_examples()


@pytest.mark.parametrize(
    ("location", "source"), EXAMPLES, ids=[location for location, _ in EXAMPLES]
)
def test_documented_python_examples(
    location: str, source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    for split in ("fit", "evaluation"):
        rows = [
            {
                "label": label,
                "text": f"Synthetic {split} example for the {label} label.",
                "source_id": f"{split}-{label}",
            }
            for label in ("human", "ai")
        ]
        (data / f"{split}.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
    exec(compile(source, location, "exec"), {"__name__": "__main__"})
