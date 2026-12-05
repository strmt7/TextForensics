"""Keep optional integration tracing aligned with the canonical coverage scope."""

from pathlib import Path

from coverage import Coverage


def test_subprocess_coverage_keeps_the_canonical_scope_and_reporting(monkeypatch):
    # The surrounding run may itself use the opt-in environment. Explicit
    # config files and a cleared selector make this comparison independent
    # of that run's data file and subprocess settings.
    monkeypatch.delenv("COVERAGE_RCFILE", raising=False)
    root = Path(__file__).resolve().parents[1]
    ordinary = Coverage(config_file=str(root / "pyproject.toml")).config
    integration = Coverage(config_file=str(root / "coverage-subprocess.ini")).config
    for name in ("source", "branch", "paths", "exclude_list", "show_missing", "skip_covered"):
        assert getattr(integration, name) == getattr(ordinary, name), name
    assert ordinary.branch and not ordinary.parallel
    assert not ordinary.patch
    assert integration.parallel and integration.patch == ["subprocess"]
