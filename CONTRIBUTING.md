# Contributing to TextForensics

TextForensics audits detector observations and the evidence that supports
them. Read the development contract before changing score meaning, report
fields, detector behavior, or benchmark evidence.
[Development contract](AGENTS.md) · [Architecture](docs/ARCHITECTURE.md) · [Quality gates](docs/QUALITY_GATES.md)

For an independent development session, the [continuation guide](CONTINUATION_PLAN.md) covers branch synchronization, pinned setup and the first two CPU checks.

## Set up the checkout

Create a virtual environment using a supported version of Python.

```bash
python -m venv .venv
```

Activate it for your shell before running the suite. Some integration
tests launch `textforensics` using the executable on `PATH`.
[Virtual environment activation](docs/INSTALLATION.md#pip--virtualenv)

```bash
python -m pip install -e ".[dev]"
textforensics --version
python -m pytest tests/
```

For a targeted change, run the affected tests before the full suite. For
example, changes to plain bundle writing need the bundle tests and the
CLI paths that create, verify, and read the output.

```bash
python -m pytest tests/test_bundle.py
python -m ruff check src tests
```

## Measure executable coverage

The ordinary Core regression gate measures branch and statement coverage
in the pytest process. Many integration tests also execute the installed
CLI or Python modules in child interpreters. For a more complete audit of
those already-tested execution paths, use the opt-in
[coverage configuration](coverage-subprocess.ini) in a fresh scratch
directory on a POSIX runner, with the virtual environment active:

```bash
(
  set -e
  coverage_dir=$(mktemp -d)
  export COVERAGE_RCFILE="$PWD/coverage-subprocess.ini"
  export COVERAGE_FILE="$coverage_dir/.coverage"
  printf 'Coverage data: %s\n' "$coverage_dir"
  python -m coverage run -m pytest tests -q --tb=short
  python -m coverage combine
  python -m coverage report --fail-under=75
  python -m coverage json -o "$coverage_dir/coverage.json"
)
```

Only combine fragments from the same checkout and run. The configuration
uses Coverage.py's [subprocess patch](https://coverage.readthedocs.io/en/7.17.1/subprocess.html)
and parallel data files, with the same source paths and exclusion rules
as the ordinary coverage gate. Record the statement, branch, and combined
coverage denominators separately. An increase from measuring subprocesses
is not equivalent to adding behavioral tests; report both measurement
changes and new regressions. This opt-in command does not change the
existing Core coverage threshold or skip/exclusion policy.

### Browser interaction coverage

The Python coverage report does not measure the browser application.
Run its authored JavaScript interaction suite with Node.js 24 (the
measured runner used 24.22.3):

```bash
node --test --experimental-test-coverage \
  --test-coverage-include='**/src/textforensics/web_ui/static/app.js' \
  --test-coverage-lines=100 --test-coverage-functions=100 \
  --test-coverage-branches=90 tests/web_ui_interactions.test.cjs
```

This uses the same named-script VM interaction harness exercised by
`tests/test_web_ui.py` when Node is available. The fixtures model DOM
elements, local requests, and charts, and check rendered evidence,
draft/history identity, missing data, downloads, comparison, and
cancellation behavior. The coverage filter measures the authored
`app.js`, not the vendored Chart.js distribution or the test harness.
It does not substitute for browser layout, keyboard/accessibility or
cross-browser qualification. Node/V8 may expose more nested functions
and branches when a scenario first executes them; report the measured
denominators with the percentages.

Use `--test-reporter=lcov` with the same include filter to save exact
line, branch, and function counts to a scratch file. Do not commit
generated coverage files.

## Build the documentation

Build the Sphinx documentation with the pinned tools. A strict build
treats warnings as failures.

```bash
python -m pip install --require-hashes -r requirements-tools-hashed.txt
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

## Document function contracts

Start public function and method docstrings with an imperative summary.
Use `Args` for the accepted values and their meaning, `Returns` for
results, `Yields` for iteration and context managers, and `Raises` for
exceptions callers should expect. Match the parameter names and order in
the signature, including keyword-only options. Use the annotations for
types and the docstring for defaults, allowed values, units, and side
effects. Functions that return only `None` can describe their effect in the
summary and omit `Returns`. Describe a property as an attribute, including
its units, sentinel values, or whether it exposes a live view when relevant.

Record whether a function writes files, reads external evidence, or
changes the representation being analyzed. For a validator, describe
which problems appear in the result and which produce an exception.
A behavioral change should update the Python, CLI, or service reference
that callers use to reach it.
[Docstring conventions](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings) · [Python API guide](docs/PYTHON_API.md)

Keep each Python example in this guide and the API guide runnable on its
own. Check the examples and compare documented argument names and order
with the source signatures using
`python -m pytest tests/test_documented_python_examples.py`.
The test also requires argument and result descriptions on the audited
product API modules, including explicit constructors and asynchronous
iterators. Add new product modules to its `PUBLIC_API_MODULES` inventory
when extending the documented API.

## Preserve evidence semantics

- Keep detector observations, applicable validation, the Trust Map, and
  provenance inspectable in the report. Record uncertainty, abstentions,
  and disagreement in the output.
- Treat a detector score as the instrument's native measurement. A
  probability needs a calibration artifact for the exact detector or
  ensemble that produced it.
- Keep the forensic core local. Document the dependencies, language and
  length coverage, consent requirements, and failure modes of any
  adapter that uses another service.
- Preserve the semantics of existing reports and case files through their
  readers. Version schema or analysis changes that alter public field
  meaning, and exercise an older artifact in the replay checks.
[Trust Model](docs/TRUST_MODEL.md) · [Adapter requirements](docs/QUALITY_GATES.md#detector-adapters)

## Verify a benchmark split

Keep source documents and their revisions together. Check the fit and
evaluation split before reporting a held-out result. Save both dataset
fingerprints and the accompanying provenance.

```python
from pathlib import Path

from textforensics import fingerprint_dataset, prove_disjointness, save_fingerprint

fit = Path("data/fit.jsonl")
evaluation = Path("data/evaluation.jsonl")

proof = prove_disjointness(fit, evaluation)
if proof.status != "verified":
    raise ValueError(f"Dataset separation is {proof.status}")

save_fingerprint(
    fingerprint_dataset(fit, name="fit", split="fit"), "artifacts/fit-fingerprint.json"
)
save_fingerprint(
    fingerprint_dataset(evaluation, name="evaluation", split="test"),
    "artifacts/evaluation-fingerprint.json",
)
```

Record the runtime revision, detector identity and configuration,
dependency lock, corpus version, selected rows, and operating point.
Report the false-positive rate, recall, and abstention with counts and
uncertainty for each relevant slice.
[Benchmark evidence](docs/BENCHMARKING.md) · [Calibration](docs/CALIBRATION.md)

## Verify the exact revision

Run the applicable gates against a clean copy of the exact Git revision
under review. Record that revision, the command, and the result together.
For a release candidate, test the installed wheel and source archive and
retain the evidence required by the release checklist.

When changing code with a mutation baseline, check the full test suite's
baseline assertions and revalidate the entries for any moved sites. Use
the saved runner configuration to resume an interrupted session. Check
the tool output for the interrupted mutation and preserve unrelated local
edits before restoring any generated changes. A completed summary is
required for the mutation gate.

For documentation or formatting-only changes, the read-only planner
compares the prior and current executable syntax trees and proposes
source-coordinate or function-fingerprint updates for the same operator
occurrences:

```bash
python scripts/plan_mutation_reanchors.py --base HEAD --module textforensics.web_ui.main
```

Choose the base revision containing the prior proof and source. Review
the JSON proposal before editing the baseline, and revalidate the
ordinary mutation checks. The planner never writes repository files,
does not authorize new equivalences, and refuses executable changes or
invalid prior proof entries.
[Mutation proof scope](docs/MUTATION_PROOF_SCOPE.md) · [Release procedure](docs/RELEASE.md) · [Current CPU handoff](docs/CPU_RELEASE_HANDOFF.md)
