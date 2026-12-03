# Python API guide

A forensic report contains detector observations, evidence coverage, and
provenance for the analyzed input. A case file records the report for later
verification. A plain bundle packages one file or a directory and pairs the
archive with a companion digest manifest.

## Build a report and package a case

```python
from pathlib import Path

from textforensics import build_forensic_bundle, verify_case_file_path, write_case_file
from textforensics.bundle import pack_bundle, read_bundle, verify_bundle

work = Path("artifacts")
case_path = work / "review.json"
archive_path = work / "review.tar.gz"

report = build_forensic_bundle(
    "The committee reviewed the updated maintenance schedule and recorded its decision.",
    deterministic=True,
)
write_case_file(case_path, report.to_dict(), deterministic=True)
assert verify_case_file_path(case_path)["valid"]

manifest = pack_bundle(case_path, archive_path)
result = verify_bundle(archive_path, expected_digest=manifest.bundle_digest)
assert result.valid, result.errors
assert read_bundle(archive_path) == read_bundle(case_path)
```

`write_case_file` creates the case and any missing parent directories.
`pack_bundle` writes the archive, its `.manifest.json` companion, and a
writer lock. Use a separate output location when packaging a directory.
Keep the archive and companion together when moving or verifying it.
[Saving cases and archives](OPERATIONS.md#saving-cases-and-archives)

## Choose a verification entry point

| Operation | Input | Result |
| --- | --- | --- |
| `verify_case_file_path` | Path to a case JSON file | Case validity and diagnostics |
| `replay_case_file_path` | Path to a case and the inputs required by its recorded analysis | Comparison of recorded and replayed evidence |
| `verify_bundle` | Plain ZIP or tar.gz archive and its adjacent manifest | Archive digest comparison, per-file statuses, and errors |
| `list_bundle` | Plain ZIP or tar.gz archive | Member names and sizes in archive order |
| `read_bundle` | Report JSON, case JSON, or an archive containing one | The report mapping used by the consistency checker |

Archive verification and case verification answer different questions.
Use case verification to check the case itself. Use archive verification
to check the package against the companion manifest or a separately
supplied digest. Use replay to compare an earlier analysis with a new run
under the recorded conditions.
[Case and archive verification](VERIFICATION.md) · [Replay with evidence](OPERATIONS.md#replay-with-a-local-evidence-registry)

## Check a dataset before measuring an operating point

Call `prove_disjointness` with the paths to the fit and evaluation JSONL
files. A verified proof records sample separation and related-source
separation. Use the corpus's source identifiers to keep excerpts and
revisions in one split. Store each manifest using `save_fingerprint` and
the `DatasetFingerprint` returned by `fingerprint_dataset`.

Select a threshold on the fit split and pass its recorded fingerprint
and the split proof to the evaluation.

```python
from pathlib import Path

from textforensics import evaluate_threshold, prove_disjointness, select_threshold

fit_path = Path("data/fit.jsonl")
evaluation_path = Path("data/evaluation.jsonl")

proof = prove_disjointness(fit_path, evaluation_path)
if proof.status != "verified":
    raise ValueError(f"Dataset separation is {proof.status}")

selection = select_threshold(fit_path, target_fpr=0.01)
evaluation = evaluate_threshold(
    evaluation_path,
    selection.threshold,
    calibration_dataset_hash=selection.calibration_dataset_hash,
    disjointness_proof=proof,
)
assert evaluation.evaluation_mode == "held_out"
```

Preserve the exact inputs, proof, and evaluation counts with the result.
A held-out mode records how the split was checked. Performance claims
also need sufficient observations for the cases and regimes being reported.
[Held-out threshold workflow](CALIBRATION.md) · [Dataset fingerprints](BENCHMARKING.md#dataset-fingerprints)
