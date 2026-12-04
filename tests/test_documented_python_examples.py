"""Check documented Python examples and argument contracts."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ("docs/PYTHON_API.md", "CONTRIBUTING.md")
PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
ARGS_SECTION = re.compile(r"^Args:[ \t]*\n((?:[ \t].*\n?|\n)*)", re.MULTILINE)
ARGS_ENTRY = re.compile(r"^    (\*{0,2}[a-zA-Z_]\w*)[ \t]*:", re.MULTILINE)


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


def test_documented_arguments_match_signatures() -> None:
    """Check Args sections against source signatures without importing modules."""
    mismatches = []
    checked = 0
    for directory in (ROOT / "src" / "textforensics", ROOT / "scripts"):
        for path in sorted(directory.rglob("*.py")):
            tree = ast.parse(path.read_bytes(), filename=str(path))
            nodes = list(ast.walk(tree))
            methods = {
                member
                for node in nodes
                if isinstance(node, ast.ClassDef)
                for member in node.body
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                and not any(
                    isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
                    for decorator in member.decorator_list
                )
            }
            for node in nodes:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                section = ARGS_SECTION.search(ast.get_docstring(node) or "")
                if section is None:
                    continue
                checked += 1
                args = node.args
                expected = [arg.arg for arg in (*args.posonlyargs, *args.args)]
                if node in methods and expected and expected[0] in {"self", "cls"}:
                    expected.pop(0)
                if args.vararg is not None:
                    expected.append(f"*{args.vararg.arg}")
                expected.extend(arg.arg for arg in args.kwonlyargs)
                if args.kwarg is not None:
                    expected.append(f"**{args.kwarg.arg}")
                documented = ARGS_ENTRY.findall(section[1])
                if documented != expected:
                    location = f"{path.relative_to(ROOT)}:{node.lineno}"
                    mismatches.append(
                        f"{location} {node.name} documents {documented}, expected {expected}"
                    )
    assert checked > 0, "No Args sections were checked."
    assert not mismatches, "\n".join(mismatches)
