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
RETURNS_SECTION = re.compile(r"^(?:Returns|Yields):[ \t]*\n(?:[ \t]*\n)*[ \t]+\S", re.MULTILINE)
FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)

# Data, analysis, and application APIs covered by the public contract audit.
PUBLIC_API_MODULES = (
    "adversarial",
    "analysis_input",
    "analyzers",
    "api",
    "atomic_io",
    "benchmark",
    "bundle",
    "calibration",
    "conditions",
    "consensus",
    "corpus_analyzer",
    "datasets",
    "detection_cache",
    "detectors",
    "diagnostics",
    "docx_history",
    "engine",
    "evidence",
    "evidence_context",
    "explain",
    "features",
    "git_history",
    "localize",
    "mcp_server",
    "mcp_tools",
    "mixed_origin",
    "model_card",
    "models",
    "native_assessment",
    "native_study",
    "observatory",
    "paired_probe",
    "paired_shift",
    "probe_corpus",
    "probe_metrics",
    "probe_runs",
    "process_provenance",
    "report",
    "result_codec",
    "retry",
    "rich_output",
    "schema",
    "semantic",
    "sentence_boundaries",
    "span_evaluation",
    "validation",
    "web_ui/main",
)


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


def _documented_parameters(
    node: ast.FunctionDef | ast.AsyncFunctionDef, *, method: bool
) -> list[str]:
    args = node.args
    expected = [arg.arg for arg in (*args.posonlyargs, *args.args)]
    static = any(
        isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
        for decorator in node.decorator_list
    )
    if method and not static and expected and expected[0] in {"self", "cls"}:
        expected.pop(0)
    if args.vararg is not None:
        expected.append(f"*{args.vararg.arg}")
    expected.extend(arg.arg for arg in args.kwonlyargs)
    if args.kwarg is not None:
        expected.append(f"**{args.kwarg.arg}")
    return expected


def _public_contract_issues(tree: ast.Module) -> list[tuple[int, str, str]]:
    issues = []
    for declaration in tree.body:
        if not isinstance(declaration, (*FUNCTION_NODES, ast.ClassDef)):
            continue
        if declaration.name.startswith("_"):
            continue
        method = isinstance(declaration, ast.ClassDef)
        if method:
            members = [
                member
                for member in declaration.body
                if isinstance(member, FUNCTION_NODES)
                and (not member.name.startswith("_") or member.name == "__init__")
            ]
        else:
            members = [declaration]
        for member in members:
            name = f"{declaration.name}.{member.name}" if method else member.name
            doc = ast.get_docstring(member) or ""
            if _documented_parameters(member, method=method) and not ARGS_SECTION.search(doc):
                issues.append((member.lineno, name, "missing Args"))
            property_getter = any(
                isinstance(decorator, ast.Name) and decorator.id == "property"
                for decorator in member.decorator_list
            )
            returns_value = member.returns is not None and not (
                isinstance(member.returns, ast.Constant) and member.returns.value is None
            )
            if (
                member.name != "__init__"
                and returns_value
                and not property_getter
                and not RETURNS_SECTION.search(doc)
            ):
                issues.append((member.lineno, name, "missing Returns or Yields"))
    return issues


def test_public_api_has_documented_contracts() -> None:
    """Require argument and result descriptions on the audited product APIs."""
    issues = []
    for module in PUBLIC_API_MODULES:
        path = ROOT / "src" / "textforensics" / f"{module}.py"
        tree = ast.parse(path.read_bytes(), filename=str(path))
        issues.extend(
            f"{path.relative_to(ROOT)}:{line} {name}: {problem}"
            for line, name, problem in _public_contract_issues(tree)
        )
    assert not issues, "\n".join(issues)


def test_public_api_contract_check_handles_methods_and_generators() -> None:
    """Pin exemptions, constructor arguments, keyword-only values and yields."""
    tree = ast.parse(
        """
def missing(value: int) -> int:
    return value

async def stream(*items: str, prefix: str) -> AsyncIterator[str]:
    \"\"\"Yield items.

    Args:
        *items: Values.
        prefix: Prefix.

    Yields:
        Prefixed items.
    \"\"\"
    for item in items:
        yield prefix + item

class Example:
    def __init__(self, value: int):
        self.value = value

    @property
    def property_value(self) -> int:
        return self.value

    @staticmethod
    def missing_result(self: int) -> int:
        \"\"\"Describe an argument.

        Args:
            self: The value.
        \"\"\"
        return self

    @staticmethod
    def missing_static(self: int) -> int:
        return self

    def empty_result(self) -> int:
        \"\"\"Return one value.

        Returns:
        \"\"\"
        return self.value

    def _private(self, value: int) -> int:
        return value
"""
    )
    assert [(name, issue) for _, name, issue in _public_contract_issues(tree)] == [
        ("missing", "missing Args"),
        ("missing", "missing Returns or Yields"),
        ("Example.__init__", "missing Args"),
        ("Example.missing_result", "missing Returns or Yields"),
        ("Example.missing_static", "missing Args"),
        ("Example.missing_static", "missing Returns or Yields"),
        ("Example.empty_result", "missing Returns or Yields"),
    ]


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
                if isinstance(member, FUNCTION_NODES)
            }
            for node in nodes:
                if not isinstance(node, FUNCTION_NODES):
                    continue
                section = ARGS_SECTION.search(ast.get_docstring(node) or "")
                if section is None:
                    continue
                checked += 1
                expected = _documented_parameters(node, method=node in methods)
                documented = ARGS_ENTRY.findall(section[1])
                if documented != expected:
                    location = f"{path.relative_to(ROOT)}:{node.lineno}"
                    mismatches.append(
                        f"{location} {node.name} documents {documented}, expected {expected}"
                    )
    assert checked > 0, "No Args sections were checked."
    assert not mismatches, "\n".join(mismatches)
