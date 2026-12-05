# Calibration Guide — TextForensics

> Updated 2026-12-02.
> See [AGENTS.md](https://github.com/strmt7/TextForensics/blob/main/AGENTS.md) for the non-negotiable development contract.

---

## 1. Calibration Methodology

### 1.1 Threshold Selection

Threshold selection chooses an operating point on a labeled calibration split.
It produces a score cutoff and observed rates for that split. The held-out
estimate comes from applying the cutoff to a separate evaluation split.

`select_threshold` reads UTF-8 JSONL rows with non-empty `text` and a
`label` of `human` or `ai`. It scores the text with the built-in
heuristic and requires examples from both classes.

The target false-positive rate defaults to 0.01. Pass a different
`target_fpr` when the evaluation plan calls for one.

```python
from textforensics import select_threshold

result = select_threshold(
    "calibration.jsonl",
    target_fpr=0.01,
)
# result.threshold → selected operating threshold
# result.observed_fpr → actual FPR at that threshold
# result.observed_tpr → TPR at that threshold
```

### 1.2 Probability Calibration

`CalibrationCurve` supports Platt, isotonic, temperature and beta
mappings. `CalibrationArtifact` binds a curve to the detector version,
provider, model, configuration, score semantics and input regime.
Probability eligibility also requires fit and evaluation provenance,
verified split disjointness and held-out calibration metrics.

The built-in heuristic emits a native pattern score. A detector that
has an eligible artifact for the exact observation can report
`calibrated_ai_probability` with its `calibration_id`.
Evaluate the mapping with held-out metrics such as Brier score and ECE.

Saved curves and dataset references apply the same numeric contracts as
their constructors. A curve's `sample_count` must be a nonnegative
integer; a dataset split's count must be a positive integer. Booleans,
fractional values and numeric strings are not valid counts. Curve
parameters must be a mapping, and score-range endpoints must be finite
numeric values, not strings or booleans. A missing legacy curve count
still defaults to zero; a missing dataset count remains invalid.


---

## 2. Validation Splits — Disjointness

### 2.1 The Contamination Rule

**AGENTS.md §12:** "Prevent benchmark contamination. Training, threshold selection, calibration, and final evaluation must be disjoint."

Keep model training, threshold selection, probability calibration where
used, and final evaluation disjoint. The built-in threshold workflow
uses the middle and right columns of this diagram.

```
┌───────────────┐   ┌───────────────┐   ┌───────────────┐
│  Training     │   │  Calibration  │   │   Evaluation  │
│  (if any)     │   │  (threshold   │   │  (held-out    │
│               │   │   selection)  │   │   metrics)    │
└───────────────┘   └───────────────┘   └───────────────┘
         │                   │                   │
         ▼                   ▼                   ▼
     Model fitting     Threshold fitted      Metrics computed
     (not done         on calibration       against threshold
      in TF core)      data only            from calibration
```

### 2.2 Disjointness Verification

`prove_disjointness` checks for shared text and shared source-document
groups. Give excerpts and revisions of one source the same
`source_document_id` and keep that group within one split. The accepted
identifiers also include `document_id`, `source_id` and `group_id`. Use
the same field and identifier namespace across splits. A matching value
in the same field links the rows. String identifiers preserve leading zeros.
An integer matches its decimal string, so `14` and `"14"` link the same
source. Null and blank identifiers are absent. An unsupported identifier
type or a row without nonempty text prevents a verified result.
Matching whitespace- and case-normalized
text links rows even when IDs differ or are absent. Version 2 follows all
these links transitively and counts each connected group spanning both
files once. A unique per-row `source_id` can therefore coexist with a
shared family `group_id`. The available identifiers determine which
relationships the check can see.

```python
from textforensics import prove_disjointness

proof = prove_disjointness("calibration.jsonl", "evaluation.jsonl")
if proof.status != "verified" or proof.group_overlap_count != 0:
    raise ValueError(f"Disjointness proof failed ({proof.status})")
```

The proof records hashes of the files it checked. Held-out evaluation
requires the inputs used for fitting and evaluation to match those hashes.
With lenient parsing, readable rows can establish contamination. Skipped
malformed rows leave disjointness unknown when no overlap is found.
Select diagnostic mode explicitly to score the remaining valid rows.

Archived v1 file proofs used the first available identifier per row
alongside normalized text. A sealed v1 proof digest can replay with a
v2 proof when every recorded measurement, status and file hash agrees.
A newly discovered link or changed group count fails that comparison.
Cases created with v2 require the v2 proof.

New DetectRL-X caches carry two identifiers. `source_id` locates the
specific observation by file, row and text field. `source_document_id`
groups the human passage with its generated and refined variants using
the canonical-LF digest of the original human text. Pass the upstream
member as `source_file` to `map_row` when reading a strategy other than
the default binary file. Preserve the parent ID when preparing the
labeled benchmark JSONL. Older caches retain their original bytes and
per-observation IDs. Rebuild them from the original pairs to recover
parent groups before qualifying a cross-strategy split.
[DetectRL-X research and source](RESEARCH.md#detectrl-x)

### 2.3 Dataset Fingerprinting

`benchmark.py` fingerprints dataset files. The dataset hash covers their
original bytes, including line endings.

```python
from textforensics import check_disjointness, fingerprint_dataset, verify_fingerprint

calibration_path = "calibration.jsonl"
evaluation_path = "evaluation.jsonl"
calibration = fingerprint_dataset(calibration_path, name="example", split="calibration")
evaluation = fingerprint_dataset(evaluation_path, name="example", split="evaluation")

verification = verify_fingerprint(calibration_path, calibration)
if not verification["valid"]:
    raise ValueError(verification["errors"])

overlap = check_disjointness(calibration_path, calibration, evaluation_path, evaluation)
if not (overlap["verified"] and overlap["disjoint"]):
    raise ValueError("Sample overlap check failed")
```

Use a full `prove_disjointness` proof for held-out evaluation. The
`check_disjointness` diagnostic reports sample overlap.

### 2.4 Benchmark Fingerprint Schema

`DatasetFingerprint.to_dict()` emits schema
`textforensics.dataset-fingerprint/v1`. The identifying fields are
`name`, `version`, `split` and `filters`. The observed evidence fields
are `sample_count`, `content_hashes`, `dataset_hash` and `created_at`.

Verification checks every per-sample hash, including duplicate
multiplicities. V1 writers could hash text alone or include its
reference label, and writers predating canonical LF preserved carriage
returns in the decoded text. The verifier accepts a complete manifest
when one historical encoding reproduces it from the file identified
by `dataset_hash`. It checks that digest on every additional read.
The sample overlap diagnostic compares canonical text across the
matched manifests, including when their writers used different encodings.
A missing hash vector on a nonempty scored sample cannot pass verification.

---

## 3. Operating Point Selection

### 3.1 Target FPR

The target FPR constrains the observed rate on labeled human examples
in the calibration split. A lower target can reduce detection power.
Report held-out human FPR and TPR together for the operating point.

### 3.2 Threshold Selection Algorithm

1. Sort the human and AI scores separately.
2. Use each distinct observed score and the next representable float
   above the maximum as candidate thresholds.
3. Use binary search to count scores greater than or equal to each
   threshold. Divide the human and AI counts by their respective
   class sizes to obtain FPR and TPR.
4. Choose the qualifying threshold with the highest TPR. At equal TPR,
   choose the lower threshold.
5. Record the observed rates and the hash of the calibration bytes scored.

### 3.3 Evaluation

`evaluate_threshold(test_path, threshold, calibration_dataset_hash=...)`
computes threshold metrics. It labels the result `held_out` only with a
verified sample-and-group proof for the exact calibration and evaluation
bytes and the fingerprint recorded when fitting the threshold. Without
a proof, the result is `diagnostic`. A proof with unknown group overlap,
contamination, or an unspecified fit fingerprint requires
`diagnostic=True` to produce metrics.

Both fitted-threshold evaluators check the row count in a verified
sample-and-group proof against the file they scored. A held-out result
requires a score for every evaluation row. The Python APIs accept
`strict=False, diagnostic=True` to inspect a file with skipped rows.
Read `skipped` in the benchmark result or the version 2 threshold
evaluation to see those exclusions. A count that disagrees with the
verified proof raises an error, including in diagnostic mode.

| Metric | Formula | Description |
|---|---|---|
| Accuracy | (TP + TN) / total | Overall correctness |
| Precision | TP / (TP + FP) | Of flagged AI, how many were truly AI |
| TPR | TP / (TP + FN) | Of true AI, how many were caught |
| Specificity | TN / (TN + FP) | Of true human, how many were correctly identified |
| FPR | FP / (FP + TN) | Of true human, how many were falsely flagged |
| FNR | FN / (FN + TP) | Of true AI, how many were missed |

### 3.4 Full Pipeline

`run_calibration_evaluation` checks disjointness, selects a threshold
and evaluates it on the separate split.

```python
from textforensics.calibration import run_calibration_evaluation

result = run_calibration_evaluation(
    "calibration.jsonl",
    "evaluation.jsonl",
    target_fpr=0.01,
)
assert result["evaluation_result"]["evaluation_mode"] == "held_out"
```

The benchmarking CLI accepts its own threshold artifact from `calibrate`.
Pass the calibration dataset to include the full proof in the benchmark.

Both fitting commands count scores at or above the cutoff as positive and
maximize AI recall within the target human FPR. At equal recall, `calibrate`
selects the lowest human FPR, then the lowest cutoff. `select-threshold`
selects the lowest cutoff among all candidates within the target. For human
scores of 0.2 and 0.6 and an AI score of 0.8 with a target FPR of 0.5,
`calibrate` selects 0.8 and `select-threshold` selects 0.6.

```bash
textforensics calibrate calibration.jsonl -o calibration.json
textforensics benchmark evaluation.jsonl --calibration calibration.json --calibration-dataset calibration.jsonl
```

Benchmark JSON defaults to `textforensics.benchmark-result/v1` for existing
consumers. Select `--result-version 2` to include class and decision counts
under `denominators` and get `null` for rates with a zero denominator.
`decisions` counts scored rows, `human` and `ai` count the reference labels,
and `predicted_ai` counts scores at or above the threshold. An AI-only
dataset leaves human false-positive rate and specificity unavailable.
The `held_out_evaluation` label describes the dataset split.
Release claims still require sufficient held-out observations for each rate.

```bash
textforensics benchmark evaluation.jsonl --calibration calibration.json --calibration-dataset calibration.jsonl --result-version 2 > result.json
textforensics verify --benchmark result.json
```

The Python API provides the same export through `benchmark_result_v2` in
`textforensics.benchmark`. Pass it the output of either benchmark function.
Verification checks the stored confusion counts and recomputes denominators
and rates independently for v2. The verifier also accepts v1 results.

---

### 3.5 Measuring detector-native decisions

`benchmark-native` runs the built-in CPU adapter once per labeled document.
It uses the returned verdict, including abstentions. In Python,
`textforensics.benchmark.benchmark_native_jsonl` also accepts a local
detector adapter. The artifact records its identity, the native score
directions observed, the input profile and the digest of the bytes read.

```bash
textforensics benchmark-native evaluation.jsonl --analysis-profile canonical-lf/v1 -o native.json
textforensics verify --benchmark native.json
```

In `textforensics.native-verdict-benchmark/v1`, both reference classes have
counts for `ai_like`, `human_like`, `abstain` and `failed`. For human rows,
the first two rates below describe false flags. For AI rows they describe
detection. All three expose their numerator, denominator, fraction and
two-sided Wilson 95% interval with z = 1.96, rounded to six decimal places.

| Rate | Numerator | Denominator |
|---|---|---|
| `ai_like_per_observation` | AI-like verdicts | All successful observations, including abstentions |
| `ai_like_per_decision` | AI-like verdicts | AI-like and human-like verdicts |
| `decision_coverage` | AI-like and human-like verdicts | All valid attempted documents, including failures |

If every human example elicits an abstention, its decision coverage is
zero and the false-flag rate among decisions is undefined. A zero
denominator gives `null` for the fraction and interval. The CLI writes
the counts and returns exit code 2 if an adapter call failed. Malformed
input fails before a file is written. Verification recomputes the
arithmetic from the stored counts. To reproduce the observations, rerun
the adapter on the original JSONL with the recorded profile.

Supply the development file to measure the native verdict on a verified
holdout relative to that file. Development rows need source text and may
omit labels. Evaluation rows need a human or AI label. Both files can
carry the source identifiers described in section 2.2.

```bash
textforensics benchmark-native evaluation.jsonl --development-dataset development.jsonl -o held-out.json
textforensics verify --benchmark held-out.json --native-split development.jsonl evaluation.jsonl
```

The v2 result includes the two file digests, row counts, sample overlap
and source-group overlap. It checks that the bytes actually scored and
the number of attempted observations match the proof. A failed adapter
call counts as an attempt. A skipped evaluation row prevents a held-out
result. Verification checks the recorded arithmetic and proof fields.
With the original files, the verifier repeats the split check and compares
the evaluation labels with the number of recorded attempts in each class.
The `split_files` field records `verified`, `mismatch`, or `not_supplied`. Repeat the benchmark to reproduce the adapter calls.

A corpus qualification also needs its release, license, sampling design,
and provenance beyond the supplied development file. The per-document
Wilson intervals assume independent observations. Repeated excerpts
from one source require a source-aware uncertainty analysis.

#### Comparing matched source documents

When one human reference and one AI reference share a source, pass its
field to `--pair-by`. The output contains the ordinary native benchmark
and a table of the two verdicts for each pair. The row is the human
endpoint's outcome and the column is the AI endpoint's outcome. Both
axes include AI-like, human-like, abstained and failed.

```bash
textforensics benchmark-native edits.jsonl --pair-by source_document_id \
  --development-dataset development.jsonl -o pairs.json
textforensics verify --benchmark pairs.json --native-split development.jsonl edits.jsonl
```

Supported fields are `source_document_id`, `document_id`, `source_id`
and `group_id`. Choose one that identifies the shared original. The
command requires one nonempty identifier and exactly one row per class
for each pair. Rows can appear in any order. It retains source identifiers and row positions
while assigning pairs, then records each detector outcome during scoring. The portable result contains
aggregate counts and digests. The scoring pass must match the input bytes
read when assigning the pairs.

Offline verification checks all 16 cells against the class totals. With
the two original files, it also checks the split and the assignment of
evaluation rows to each other. Append `--rerun-native` to rerun the available built-in CPU adapter. This
checks the complete aggregate artifact, including transitions that could
differ while preserving the same marginal counts. Read
`native_observations` for the outcome. An unavailable detector or a
difference leaves the requested verification incomplete. Pairing describes the supplied source
field. Population-level uncertainty also depends on the sampling design.

#### Checking a predeclared operating point

Use the paired holdout and its two original JSONL files to check a fixed
human false-positive ceiling, AI recall floor and decision coverage floor.
Choose these values and the number of slices in the comparison family
before opening the held-out results.

```bash
textforensics assess-native pairs.json --native-split development.jsonl edits.jsonl \
  --human-fpr-ceiling 0.01 --minimum-ai-recall 0.50 \
  --minimum-decision-coverage 0.50 --family-slices 4 --rerun-native \
  -o assessment.json
```

The command verifies the paired result and checks that different pair
IDs have no shared declared source identifier or identical normalized
text. The original source groups are the sampling units. Corpus
construction still determines whether the groups are independent. With
`--rerun-native` the installed built-in detector must reproduce the
original verdicts. The Python API can assess recorded local adapter
outcomes with the same split checks.

Each slice gets four one-sided exact binomial tests. Human false flags
and AI recall count abstentions in the denominator. The two coverage
checks count AI-like and human-like decisions in each reference class.
Each test uses the familywise allowance from `--alpha` (default 0.05)
divided by four times `--family-slices`. The recorded p-value tests the
specified ceiling or floor. The interval decision follows from
inverting the corresponding exact binomial test. The binomial model
assumes independent source outcomes with a common event probability for
the reference class within a slice. The Bonferroni adjustment allows
dependence between valid tests in the same family. Account for repeated
sources within a slice when choosing the sampling unit and test method.
[NIST exact binomial limits](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm) · [NIST Bonferroni method](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm)

The resulting `textforensics.native-operating-point-assessment/v1`
contains benchmark and split digests, counts, denominators, test targets
and p-values. Exit code 0 means every criterion passed. Exit code 2
means a criterion failed or detector failures left the observations
incomplete. An invalid benchmark or source split exits with code 3.
Each result covers a single slice. Save an assessment for every
prespecified slice and use each result when reviewing a family claim.
Use the statistical assessment with the provenance, scope and sample
requirements of the validation registry for any Trust Map claim.

With `jsonschema` installed, you can inspect a saved assessment before
obtaining the source files.

```bash
textforensics schema validate --type native-operating-point-assessment assessment.json
```

The named validator checks the report shape, finite probabilities,
categorical totals, rates, familywise error allowance, and whether
the decisions follow from the recorded p-values. It accepts internally
consistent reports for all three assessment outcomes. Exit code 0 means
the report is consistent. Exit code 2 means validation found errors.
Use full replay to recalculate the p-values and check the original
benchmark and split files.
[Packaged assessment schema](../src/textforensics/schemas/native-operating-point-assessment.schema.json)

To verify an archived assessment, supply its benchmark and the two
original split files. The command uses the saved targets, family size,
alpha, and observation check. It reruns the built-in CPU detector when
the saved assessment records reproduced observations. The benchmark
identity uses the canonical JSON encoding, so changes to whitespace or
object key order preserve that identity.

```bash
textforensics verify-native-assessment assessment.json pairs.json \
  --native-split development.jsonl edits.jsonl
```

The result gives the exact assessment file digest and lists differing
top-level fields. Exit code 0 means the assessment reproduced, including
an assessment with unmet criteria or incomplete observations. Exit code 2
means the benchmark digest or recorded result differs. Invalid artifacts
or split inputs exit with code 3.

Record the Python version, operating system, and package revision with
the original run. Replay compares numeric fields exactly. If `checks`
differs after an environment change, rerun in the original environment to
check whether the difference comes from its floating-point math library.
[Python math implementation](https://docs.python.org/3.15/library/math.html#module-math)

#### Replaying against a predeclared study plan

Prepare a plan for each slice before inspecting its holdout results.
Choose the pairing field and targets for the study. Use the same family
size and error allowance across its prespecified slices. This example
uses the built-in CPU adapter and requires replay at assessment time.

```bash
textforensics prepare-native-study-plan edits.jsonl --development-dataset development.jsonl \
  --pair-by source_document_id --human-fpr-ceiling 0.01 --minimum-ai-recall 0.5 \
  --minimum-decision-coverage 0.5 --alpha 0.05 --family-slices 4 \
  --rerun-native -o study-plan.json
```

Preparation checks the split and pair layout and writes the installed
detector identity and exact split digests. It makes no detector calls.
Use `--analysis-profile canonical-lf/v1` to choose that input profile.
An invalid policy, linked pair, or unverified split exits with code 3
before writing a plan.

With `jsonschema` installed, run
`textforensics schema validate --type native-study-plan study-plan.json`
to check the plan's format and settings. This check requires only the plan
file. The later assessment checks that its detector and split identities
match the verified benchmark.
[Study plan schema](../src/textforensics/schemas/native-study-plan.schema.json)

Check whether the planned pair count could meet its targets before
running the detector.
[Sample feasibility](#checking-sample-feasibility-before-measurement)

Run the measurement with the plan and the original development and
evaluation files. The command uses the plan's profile and pairing field.
It checks the installed built-in detector's identity and compares the
verified split to the planned digests before scoring. While checking the
pair layout it also checks all declared source fields and normalized text
for links between pair IDs. A linked cohort or identity mismatch exits
with code 3 before writing a benchmark. Leave `--analysis-profile` and
`--pair-by` unset when supplying `--study-plan`.

```bash
textforensics benchmark-native edits.jsonl --development-dataset development.jsonl \
  --study-plan study-plan.json -o pairs.json
```

Pass the same plan to `assess-native` to apply its targets, family settings,
and observation mode.

```bash
textforensics assess-native pairs.json --native-split development.jsonl edits.jsonl \
  --study-plan study-plan.json -o assessment.json
```

Mixing `--study-plan` with manual policy options exits with a usage error.
The command checks the planned identities against the benchmark before
opening the split files. It verifies those original files and, when
`native_observations` is `reproduced`,
repeats the detector observations. Use `not_checked` for a study that relies
on recorded local adapter outcomes. A mismatched or invalid plan exits with
code 3 before writing a report. A valid plan uses the same assessment schema
and outcome codes as manual settings, including code 2 for unmet criteria.

Save the original plan, benchmark, assessment, and split files together.
Replay them with the same plan.

```bash
textforensics verify-native-assessment assessment.json pairs.json \
  --native-split development.jsonl edits.jsonl --study-plan study-plan.json
```

A plan mismatch returns code 2 with paths such as
`study_plan.human_fpr_ceiling` before detector replay. A malformed plan
returns code 3. The result includes the plan file's SHA-256 digest so it
can be matched to the reviewed copy. Keep the study registration or
dated record alongside the file to establish when the policy was fixed.
[OSF preregistration guidance](https://help.osf.io/article/330-registrations)

#### Verifying a registered study family

Before reviewing outcomes, prepare a family registration from the saved
plans. Give each prespecified slice a unique ID. Both plans in this
two-slice example use `alpha` of 0.05 and `family_slices` of 2.

```bash
textforensics prepare-native-study-family \
  --plan articles articles-plan.json --plan reviews reviews-plan.json \
  -o family.json
```

The command reads only the plans. It checks that their policies agree on
the family size and error allowance, rejects equivalent plans under
different IDs, and records the SHA-256 digest of the exact bytes it read
for each plan. An invalid or unreadable plan exits with code 3 before
the output is written. Archive `family.json` and the referenced plans with
the dated study record.

Run the plan check before accessing the holdout files. Supply the saved
registration and the plan paths for the whole family.

```bash
textforensics check-native-study-family family.json \
  --plan articles articles-plan.json --plan reviews reviews-plan.json \
  > family-plan-check.json
```

The report records the registration digest and one status for every
registered slice. It identifies missing, duplicate, changed, and invalid
plans, as well as IDs absent from the registration. Exit code 0 means the
plans match the registration and share the registered family policy.
Exit code 2 means the check found an issue. An invalid or unreadable
registration exits with code 3. Measurement and replay perform the split
and outcome checks.

When measuring or assessing one registered slice, add
`--registered-slice family.json articles` alongside its `--study-plan`.
The command checks the slice ID, exact plan digest, family size, and
shared error allowance before opening the benchmark or split files.
For example, measure and assess the articles slice with the registration.

```bash
textforensics benchmark-native articles-eval.jsonl --development-dataset articles-dev.jsonl \
  --study-plan articles-plan.json --registered-slice family.json articles -o articles-pairs.json
textforensics assess-native articles-pairs.json --native-split articles-dev.jsonl articles-eval.jsonl \
  --study-plan articles-plan.json --registered-slice family.json articles -o articles-assessment.json
```

If the plan differs from the registered file, the command exits with code
3 before writing a report. Retain the dated registration and the exact
plans for later replay.

With `jsonschema` installed, `textforensics schema validate --type native-study-family family.json`
checks the registration alone. To replay the family, pass the original
files for every slice. Keep the report with the registration.

```bash
textforensics verify-native-study-family family.json \
  --slice articles articles-plan.json articles-assessment.json articles-pairs.json articles-dev.jsonl articles-eval.jsonl \
  --slice reviews reviews-plan.json reviews-assessment.json reviews-pairs.json reviews-dev.jsonl reviews-eval.jsonl \
  > family-verification.json
```

The report includes the registration digest, any unregistered slice IDs,
and a row for every registered slice. A row records missing or repeated
inputs, a mismatched or invalid plan, a replay failure, or a reproduced
outcome. Changing JSON whitespace changes a plan's file digest. Two
registered plans with identical decoded settings count as a duplicate
even when their file digests differ. Compare the returned registration
digest to the independently preserved dated copy.

Exit code 0 means every registered assessment reproduced with its planned
settings. Its `outcome` is `passed` when all slices met their criteria,
`criteria_not_met` when observations are complete and at least one slice
missed a target, or `incomplete` when any slice has incomplete observations.
Exit code 2 means the family did not verify, and its outcome is `incomplete`.
An invalid or unreadable registration exits with code 3.
[Family registration schema](../src/textforensics/schemas/native-study-family.schema.json) · [TOP results transparency](https://www.cos.io/initiatives/top-guidelines)

#### Minimum sample sizes for the false-positive check

At a ceiling of `p`, zero human flags among `n` independent sources have
p-value `(1 - p) ** n`. For `K` prespecified slices the check can pass at
zero flags once `(1 - p) ** n <= alpha / (4 * K)`. At familywise alpha
0.05, the smallest human sample per slice is as follows.

| Slices in the family | 1% ceiling | 5% ceiling |
| ---: | ---: | ---: |
| 1 | 437 | 86 |
| 4 | 574 | 113 |
| 20 | 735 | 144 |

These are zero-event lower bounds for one criterion. Plan for nonzero
flags, detector failures, and the power needed for recall and both coverage
checks. Count independent human sources and paired AI references, and keep
all four criteria and the family size fixed before reviewing the holdout.
The Trust Map's own [native false-positive evidence requirements](#36-qualifying-native-false-positive-evidence)
also apply to registry records, including the 100-human-outcome minimum.

#### Checking sample feasibility before measurement

Use the plan and its original files to check the eligible pair count
against all four planned tests.

```bash
textforensics check-native-study-feasibility study-plan.json \
  --native-split development.jsonl edits.jsonl -o feasibility.json
```

The command verifies the two split digests and checks links between
source pairs without running the detector. It evaluates the same exact tests as
`assess-native` at zero human false flags, full AI recall, and full
decision coverage in each class. The report records the digests of the
verified inputs, `pair_count`, `per_check_alpha`, and the four
`best_case_p_value` and `can_pass` results.

Exit code 0 means every criterion could pass with perfect outcomes.
Exit code 2 means at least one criterion cannot pass with that pair
count. Both cases produce a report. An invalid plan or split exits with
code 3 and leaves any existing report intact. A zero false-positive
ceiling or a floor of one cannot pass these tests with any finite
sample. A feasible design still needs power calculations at plausible
rates and evidence that its sampling assumptions hold.
[Exact one-sided binomial test](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binomtest.html)

#### Planning for nonzero false positives

For a fixed sample size, find the largest flag count `x` whose exact
binomial lower tail at the ceiling meets `alpha / (4 * K)`. At an assumed
true false-positive rate `p`, the probability of observing at most `x`
flags gives the power of that check. To make the probability that every
slice clears the false-positive check at least 80%, target per-slice
power of `1 - 0.20 / K`. This lower bound follows from the union bound
and allows dependence between slices. The binomial model still requires
independent human sources within each slice.

These fixed-size examples use a 1% ceiling and familywise alpha of 0.05.
The assumed rates are inputs for planning a study.

| Slices | Assumed human FPR | Human sources per slice | Most flags that pass | Rounded lower bound for every slice to pass |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.3% | 1,273 | 5 | 81.3% |
| 1 | 0.5% | 3,002 | 18 | 81.9% |
| 4 | 0.3% | 2,495 | 12 | 83.3% |
| 4 | 0.5% | 5,692 | 37 | 80.2% |
| 20 | 0.3% | 3,888 | 20 | 82.8% |
| 20 | 0.5% | 9,164 | 62 | 81.9% |

Choose a fixed sample size and a plan for unavailable observations
before scoring. For recall and both decision-coverage checks, apply the
corresponding upper binomial tails and allocate power across every
criterion the study requires. A detector failure leaves the native
assessment incomplete. The table covers only the human false-positive
checks. [Exact binomial limits](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm) · [Binomial distribution reference](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binom.html)

#### Recording native-verdict evidence

Use `textforensics.evidence-record/v2` when the evaluation measures a
fixed categorical decision rule. Keep `auroc`, `tpr_at_fpr_0_01` and
`tpr_at_fpr_0_05` present as `null` for any unmeasured score metrics.
Report measured `fpr_native` and `tpr_native` with their confidence
intervals, sampling method and sample counts. Set
`fpr_native.operating_point` to the identifier of the fixed rule used
for both native estimates. The assessment's criterion p-values describe
the individual tests. Record the observed estimates and their intervals
in the evidence record.

When a draft record cites the exact paired holdout, compare its named
slice with the original assessment before registry review.

```bash
textforensics verify-native-assessment assessment.json pairs.json \
  --native-split development.jsonl edits.jsonl --study-plan study-plan.json \
  --evidence-record record.json articles
```

The optional record comparison checks the original detector identity and
evaluation file digest, the dataset and slice counts, and the native FPR
and AI recall rates with their measured denominators. Give both rates
their full precision or use the native benchmark's six-decimal rounding.
Abstentions count in each denominator. An incomplete assessment has no
rates eligible for this comparison. Supply the record's exact slice ID.

The result includes the record's file digest and any differing field
paths. Exit code 0 means the supplied measurements agree, including
assessments with unmet criteria. A mismatch or incomplete observations
exit with code 2. Invalid inputs or an unknown slice ID exit with code
3. Review the confidence intervals, operating-point description,
license, and scope alongside the statistical checks before recording a
qualification claim.

Run `textforensics schema validate --type evidence-record record.json`
before adding a reviewed record to the registry supplied by
`--validation-registry`. Records using `textforensics.evidence-record/v1`
retain their original format and continue to require all three score metrics.

#### OpAI-Bench endpoint pilot

The CPU pilot paired each human seed (`v0`) with its fully AI-edited
endpoint (`v8`) at upstream revision `072c03c7051409346aaba05168d183cf6d863ee9`.
The authors distinguish the row's `record_id` from the source's
`document_hash_id`, which links edits of the same original document.
They list Apache-2.0 and describe the corpus as research and evaluation data.
[Pinned dataset card](https://huggingface.co/datasets/OpAI-Bench1/OpAI-Bench/blob/072c03c7051409346aaba05168d183cf6d863ee9/README.md)

In each upstream split, the selection takes eight consecutive
trajectories at 16 evenly spaced starting positions, including the first
and last possible blocks. Each trajectory has nine versions. The 256
development rows cover 115 distinct sources. The 256 evaluation rows
cover 128 distinct sources, with 32 pairs in each of abstracts, essays,
news and reports. The split check found zero shared samples and zero
shared source groups.

| Evaluation endpoint | AI-like | Human-like | Abstained | Failed |
|---|---:|---:|---:|---:|
| Human seed | 0 | 69 | 59 | 0 |
| Fully AI-edited | 0 | 71 | 57 | 0 |

The built-in adapter at `e246cf5` missed every edited endpoint at its
native decision rule on this sample. Its human decision coverage was
69/128 and its edited-endpoint coverage was 71/128. The worst-slice
false-positive rate remains unknown. Each domain supplies 32 human
sources, and the two endpoints of each pair share an original document.
[Aggregate artifact](validation/opai-native-pilot.json) · [Measured code](https://github.com/strmt7/TextForensics/commit/e246cf56260a65eb2545a4cdec78d94702c41ddb)

The paired result shows 34 of 128 sources changed between human-like
and abstained after editing. Overall decision coverage changed by just
two documents. All AI-like and failed transition counts were zero.

| Upstream domain | Pairs | Human-like both times | Human-like to abstain | Abstain to human-like | Abstained both times |
|---|---:|---:|---:|---:|---:|
| Abstracts | 32 | 13 | 4 | 8 | 7 |
| Essays | 32 | 14 | 3 | 5 | 10 |
| News | 32 | 23 | 3 | 2 | 4 |
| Reports | 32 | 3 | 6 | 3 | 20 |
| **All** | **128** | **53** | **16** | **18** | **41** |

Each domain measurement uses the same development file and detector.
The reproduction reads the upstream domain field for each endpoint,
checks the split and assignments, and compares every cell and digest
with the recorded result. The optional output is a portable full-cohort
paired benchmark. The verifier can check its arithmetic offline.
[All five transition matrices and file digests](validation/opai-native-pairs.json)

```bash
python scripts/reproduce_native_opai.py --paired-output pairs.json
textforensics verify --benchmark pairs.json
textforensics verify --benchmark docs/validation/opai-native-pilot.json
```

#### Follow-up on 512 previously unused sources

The follow-up selected 128 pairs per domain from the same pinned upstream
test split. It used 160 evenly spaced blocks of eight trajectories and
excluded source identifiers found in either pilot file. Within each domain,
it selected the 128 smallest seeded hashes of the remaining identifiers
before calling the detector. An initial 96-block design had fewer than
128 eligible pairs in two domains, so the sampling frame was expanded
before scoring. Each domain passed sample and source-group overlap
checks against the two earlier pilot files combined.

| Upstream domain | Pairs | Human-like among human seeds | Human-like among edited endpoints | Verdict changed |
|---|---:|---:|---:|---:|
| Abstracts | 128 | 64 | 62 | 38 |
| Essays | 128 | 62 | 96 | 40 |
| News | 128 | 103 | 107 | 20 |
| Reports | 128 | 27 | 39 | 26 |
| **All** | **512** | **256** | **304** | **124** |

There were zero AI-like verdicts and zero failed detector calls in either
reference class. Remaining outcomes were abstentions. At 128 human seeds
per domain, the one-sided 95% exact binomial upper limit after zero flags
is about 2.31% if the sources are independent. This remains above a 1%
ceiling. The native decision rule also had zero recall on these edited
endpoints. Broader claims require independent corpora and a prospectively
specified decision rule.
[Follow-up transition matrices and evaluation digests](validation/opai-native-extension.json) · [Pinned OpAI-Bench source](https://huggingface.co/datasets/OpAI-Bench1/OpAI-Bench/tree/072c03c7051409346aaba05168d183cf6d863ee9/viewer/default)

Install `pyarrow` and run the reproduction on a CPU. It verifies the pinned
Parquet digests, reconstructs the earlier pilot files, runs the detector
on the new files, and checks each transition again through native replay.
Use `--shards DIRECTORY` to reuse the verified downloads across runs.

```bash
python -m pip install pyarrow
python scripts/reproduce_native_opai_extension.py
```

#### Exploratory lexical classifiers

Two CPU baselines use TF-IDF and logistic regression. One uses character
3–5-grams and the other word unigrams and bigrams. They share lowercasing,
a minimum document frequency of two, `C=1`, and the same grouped fit and
cutoff sets. The script orders source IDs by a fixed seeded hash. It
uses 87 distinct pilot development sources for fitting and the remaining
28 for cutoff selection. The cutoff is the next float above the largest
human calibration score. Each model decides on every evaluated row.
The script measures raw decision scores and categorical flags. It leaves
authorship probability calibration outside this experiment.

Each cell below shows AUROC and the number of human and edited endpoints
flagged out of 128 per class. The false-positive rate rises in the report domain even though both
models rank its endpoints well.

| Domain | Character AUROC | Character human / edited flags | Word AUROC | Word human / edited flags |
|---|---:|---:|---:|---:|
| Abstracts | 0.981 | 0 / 78 | 0.964 | 0 / 66 |
| Essays | 0.979 | 0 / 72 | 0.963 | 0 / 62 |
| News | 0.914 | 0 / 47 | 0.915 | 0 / 22 |
| Reports | 0.894 | 15 / 92 | 0.933 | 2 / 78 |

Both measured report-slice false-positive rates exceed 1%. The 28-source
cutoff set and 128-source per-domain checks also leave substantial
uncertainty. These lexical baselines are candidates for an experiment on
unseen corpora with a larger cutoff cohort. They remain research code.
[Exact exploratory metrics](validation/opai-linear-feasibility.json)

```bash
python -m pip install pyarrow==24.0.0 scikit-learn==1.9.1
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python scripts/reproduce_native_opai_extension.py --linear-feasibility
```

#### Transfer to a separate corpus

The frozen classifiers and cutoffs from the OpAI-Bench experiment were
applied to the pinned MAGE `test.csv`. The CSV contains 56,819 records.
Sampling removes normalized-text duplicates across the file, excludes
ambiguous text if its class or domain conflicts, then selects the 768
lowest seeded content hashes per class and domain. Five duplicate
occurrences were found, with no class or domain conflicts. The script
checks each evaluation file against the original fit and cutoff files.
MAGE does not provide identifiers for the original sources of all
variants. Content deduplication establishes exact normalized-text
separation. Independence between individual observations remains a
sampling assumption.

The counts are human / machine flags out of 768 per class. These machine
examples come from the MAGE generation test file. The OpAI-Bench study
used fully edited human originals, so the transfer changed both corpus
and regime.

| MAGE domain | Character model | Word model |
|---|---:|---:|
| `cmv` | 0 / 8 | 0 / 2 |
| `eli5` | 0 / 6 | 0 / 2 |
| `hswag` | 0 / 6 | 0 / 1 |
| `roct` | 0 / 2 | 0 / 0 |
| `sci_gen` | 1 / 97 | 2 / 26 |
| `squad` | 0 / 60 | 3 / 10 |
| `tldr` | 0 / 12 | 0 / 1 |
| `wp` | 0 / 6 | 0 / 0 |
| `xsum` | 0 / 5 | 0 / 0 |
| `yelp` | 0 / 2 | 0 / 0 |

Before scoring, the transfer check set a 1% human false-positive ceiling
and a 50% minimum recall for direct generation. Each model gets one-sided
exact binomial bounds with a Bonferroni allocation of `0.05 / 20` across
its ten FPR and ten recall checks. The best observed domain recall was
97 / 768 for the character model and 26 / 768 for the word model. Both
fell below the recall requirement in every domain. The built-in adapter
flagged 33 of 7,680 machine examples and zero human examples. It abstained
on all 768 human examples in both `hswag` and `roct`. The artifact includes
lexical AUROC, interval bounds and native abstentions for every domain.
The repository stores aggregate results and file fingerprints. MAGE's metadata says Apache-2.0 and its
repository badge says CC BY 4.0. Underlying source terms vary.
[Exact transfer artifact](validation/opai-mage-transfer.json) · [MAGE paper](https://aclanthology.org/2024.acl-long.3/) · [Pinned MAGE dataset](https://huggingface.co/datasets/yaful/MAGE/tree/342663f0a2b775455c023f5d36a1341ff0ec5402)

```bash
python -m pip install pyarrow==24.0.0 scikit-learn==1.9.1
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python scripts/reproduce_opai_mage_transfer.py
```

The script can reuse the OpAI shard cache with `--shards DIRECTORY` and
the verified MAGE file with `--mage-csv FILE`.

#### Native stability under fixed-width wrapping

This diagnostic holds the detector and documents fixed. Within each
paragraph, it collapses existing whitespace, then wraps at 72 columns
without splitting words or hyphenated terms. The script confirms that the
whitespace-delimited token sequence survives and compares original and
wrapped inputs with `canonical-lf/v1`.

| Cohort | Reference class | Inputs | Rewrapped | Score changes | Verdict changes |
|---|---|---:|---:|---:|---:|
| MAGE test slice | Human | 7,680 | 7,484 | 79 | 12 |
| MAGE test slice | Generated | 7,680 | 7,657 | 106 | 11 |
| OpAI-Bench follow-up | Human | 512 | 512 | 28 | 1 |
| OpAI-Bench follow-up | Fully edited | 512 | 512 | 28 | 2 |

Every verdict change was between `human_like` and `abstain`. There were
no failed pairs. Eleven of the 23 MAGE verdict changes came from the
`sci_gen` slice. This measures sensitivity to one representation change.
It does not estimate stability for PDF extraction, other formatting
operations, or new populations. The artifact records both directions
of change by class and domain.
[Measured transitions](validation/native-line-wrap.json)

```bash
python -m pip install pyarrow==24.0.0
python scripts/reproduce_native_line_wrap.py \
  --shards /path/to/opai-cache --mage-csv /path/to/mage/test.csv
```

Omit either cache argument to download that corpus inside a temporary
directory. The script checks selected input bytes against the original
benchmarks before comparing the aggregate results.

### 3.6 Qualifying native false-positive evidence

Trust Map v3 derivation v2 evaluates the human sample count of each
required `fpr_native` metric. A reviewed record can describe a larger
slice than the subset with completed measurements. The FPR gate uses
its measured denominator and requires at least 100 human outcomes.

For zero flags in `n` independent human outcomes, the one-sided 95%
exact upper limit solves `(1 - p)^n = 0.05`. It first falls below 1% at
299 outcomes. The gate rejects a zero-width interval after zero flags
and evaluates the exact upper limit alongside the recorded interval.
Both must clear the ceiling. `zero_event_upper_95_by_record` retains
the computed bounds by record and slice for inspection. Repeated texts
from the same source need a sampling and uncertainty plan before their
measurements can support a population claim.
[NIST binomial confidence limits](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm)

## 4. Artifact Format

### 4.1 Calibration Artifact

`select-threshold` and `create_threshold_selection_artifact` emit
`textforensics.threshold-selection/v1` with `mode="calibration_only"`.
The artifact records the detector identity, selected threshold, class
counts, target FPR and observed FPR and TPR on the calibration split.
`calibration_dataset_hash` identifies the bytes read and
`calibration_record_hash` covers the other fields in the record.
Selection uses the current built-in scorer. Use `--detector-id` and
`--detector-version` to require a particular built-in identity. An
identity mismatch stops selection before the file is read.

Use `select-threshold --result-version 2` to preserve the measured
false positives, true positives, and skipped rows as well. This version
records the inclusive higher-is-AI rule and the cutoff search. Among
cutoffs meeting the target human FPR, the solver maximizes recall and
selects the lowest cutoff at equal recall. It considers every observed
score and the next representable float above the largest score.

```bash
textforensics select-threshold fit.jsonl --result-version 2 -o fit.json
textforensics verify --calibration fit.json --threshold-fit fit.jsonl
```

Artifact verification checks the record digest, fit policy, scorer
identity, operating point and rate arithmetic. Fit replay also checks the
original file fingerprint and repeats the search at the saved target FPR.
It compares the selected cutoff, class and positive counts, skipped rows,
and measured rates. A successful replay sets `fit_file` to `verified`
and `fit_observations` to `reproduced` in the calibration report. The
standalone check validates the digest of the original record, including
its timestamp and warning. The replay comparison excludes those fields
and the digest. Held-out performance uses a separate evaluation dataset.

The `calibrate` CLI command emits the threshold artifact used by
`benchmark --calibration`, with schema `textforensics.calibration/v1`.
Detector-local probability artifacts follow the separate
`CalibrationArtifact` contract described in §1.2.

### 4.2 Evaluation Result

Use the CLI to produce a v2 held-out evaluation from a saved selection
and both original datasets.

```bash
textforensics evaluate-threshold held-out.jsonl --selection fit.json \
  --fit-dataset fit.jsonl -o evaluation.json
```

The command reproduces the cutoff on the fit file, then verifies
sample and source-group separation before scoring the evaluation. It
writes JSON to stdout by default. With `-o` it writes the result to the
requested file and prints its path. Choose an output path distinct from
all three inputs.

The Python API serializes `EvaluationResult` as
`textforensics.evaluation-result/v1`. The output contains
`evaluation_mode`, `disjointness_status`, `overlap_count`, the file
hashes, the threshold, the confusion counts and the measured rates.
Use `evaluation_mode` to distinguish a verified held-out result from a
diagnostic run.

Select `result_version=2` when serializing an `EvaluationResult` or calling
`run_calibration_evaluation`. The v2 result includes the same denominators
as benchmark v2. It records skipped rows and names the scored detector,
its version, native score direction, and inclusive threshold rule. A zero human
denominator yields a `null` false-positive rate.

```python
import json
from pathlib import Path

from textforensics.calibration import run_calibration_evaluation

run = run_calibration_evaluation("fit.jsonl", "held-out.jsonl", result_version=2)
Path("evaluation.json").write_text(
    json.dumps(run["evaluation_result"], allow_nan=False),
    encoding="utf-8",
)
```

`textforensics verify --benchmark evaluation.json` recalculates the rates
for either version. For v2 it also checks the stated operating point and
the recorded split metadata for held-out results. V2 held-out results
require at least one evaluated row and a score for every row.

To reproduce a held-out v2 evaluation with the installed built-in scorer,
pass the original files in fit and evaluation order.

```bash
textforensics verify --benchmark evaluation.json --threshold-split fit.jsonl held-out.jsonl
```

Replay checks both file fingerprints, the evaluation row count, sample
and source-group separation, and the detector ID and version. It applies
the recorded inclusive cutoff and compares the resulting confusion counts,
denominators, and rates. A successful report sets `split_files` to
`verified` and `threshold_observations` to `reproduced`. The creation
timestamp is excluded from the comparison.

To check that the saved evaluation cutoff matches the reproduced
selection, replay both v2 artifacts together.

```bash
textforensics verify --calibration fit.json --threshold-fit fit.jsonl \
  --benchmark evaluation.json --threshold-split fit.jsonl held-out.jsonl
```

The verifier requires agreement on the scorer, fit fingerprint and cutoff
before replaying held-out observations. The benchmark report sets
`threshold_selection` to `matched` when these records agree. Check
`overall_valid` for the completed fit and evaluation outcome.

The NIST GenAI Text Challenge uses separate development and test data.
The scikit-learn guide also distinguishes selecting a decision cutoff
from evaluating a fixed cutoff. [NIST data resources](https://ai-challenges.nist.gov/uassets/GenAI_Text2026_Evalplan.pdf#page=9) · [Decision threshold guide](https://scikit-learn.org/stable/modules/classification_threshold.html)

### 4.3 Artifact Loading and Validation

`load_threshold_artifact(path)` returns the original dictionary for both
threshold-selection versions and the benchmark calibration format.
Benchmark artifacts use `recommended_threshold` and
`calibration_dataset_sha256`. Archived aliases remain readable. A record
containing conflicting aliases raises an error. A cutoff must be a
finite number representable on the scoring scale. Non-null optional
legacy target FPR, observed FPR and observed recall must be numeric
rates in [0, 1]; old records that omit them remain readable. The
threshold-selection and evaluation record serializers reject nonnumeric
or non-finite measured rates before writing them. For selection v2,
the loader also checks the record digest, counts, policy and operating point.
In Python, pass `selection_version=2` to `run_calibration_evaluation` to
retain this fit record and `result_version=2` for the evaluation record.

### 4.4 Schema Catalog

The `threshold-selection` and `evaluation-result` catalog entries
describe the v2 JSON records. Use `schema show` with either name to
export its JSON Schema. Listing and export load the packaged definitions
directly. With a working `jsonschema` installation, validate saved records
using the CLI.

```bash
textforensics schema validate fit.json --type threshold-selection
textforensics schema validate evaluation.json --type evaluation-result
```

Schema validation checks required fields, types, declared scoring
rules, and held-out metadata. Diagnostic evaluations can carry empty
fit fingerprints. Rates with no denominator are represented as `null`.
The verifier checks record digests, consistency between counts and
rates, and reproduction from the supplied data. Artifact verification
also reads archived v1 records.
[JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12/)

---

## 5. Revalidation Triggers

Calibration artifacts are detector-version-bound. The following changes **invalidate** existing calibration and require revalidation:

### 5.1 Mandatory Revalidation

| Trigger | Why |
|---|---|
| **Detector version change** | Model weights, architecture, or logic changed |
| **Detector score semantics change** | Score direction, range, or meaning changed |
| **Detector family change** | Methodological approach changed |
| **Provider, model, configuration or regime change** | Probability calibration is tied to the exact observation identity |
| **Calibration dataset change** | Different data → different threshold |
| **Target FPR change** | Different operating point required |

### 5.2 Recommended Revalidation

| Trigger | Why |
|---|---|
| **Platform dependency update** | Numerical differences from library updates |
| **Benchmark drift detection** | Drift observatory flagged behavioral change |
| **New slice evidence** | Previously unseen domain/language may need re-evaluation |
| **Expiry date passed** | Capability claim `valid_until` date reached |

### 5.3 Revalidation Process

```
1. Identify the detector and its current version
2. Confirm calibration dataset is still appropriate
3. Confirm calibration and evaluation splits are still disjoint
4. Run select_threshold() on calibration data
5. Validate no contamination with test data
6. Run evaluate_threshold() on held-out data
7. Compare new vs. old artifact:
   - Threshold changed? By how much?
   - FPR within target?
   - TPR regression? By how much?
8. Create new artifact; archive old artifact
9. Register new capability claim with evidence
```

### 5.4 Drift Observatory as Revalidation Signal

The drift observatory (`observatory.py`) automatically detects calibration-relevant changes:

- `calibration_artifact_changed` → calibration artifact changed between snapshots
- `calibrated_probability_shift` → probabilities shifted among pairs with matching calibration and detector context
- `score_distribution_shift` → raw scores moved significantly
- `human_false_positive_rate_increase` → human false-positive rate increased

When any of these are flagged, revalidation should be initiated.

---

## 6. Calibration Pipeline Checklist

Before a calibration artifact is considered release-ready:

- [ ] A verified sample-and-group proof covers the exact calibration and evaluation datasets
- [ ] Calibration dataset fingerprint is committed
- [ ] Evaluation dataset fingerprint is committed
- [ ] Threshold is finite and selected for the declared operating point
- [ ] Observed FPR ≤ target FPR on calibration data
- [ ] Evaluation metrics recorded on held-out data
- [ ] Artifact `calibration_record_hash` matches recomputation
- [ ] Artifact `calibration_dataset_hash` matches committed fingerprint
- [ ] Detector ID and version are recorded
- [ ] Capability claim is registered with `VALIDATED` tier and `EXECUTED` evidence
- [ ] Old calibration artifacts are archived (not deleted)
- [ ] Drift observatory baseline snapshot exists

---

## 7. Calibration and the Trust Map

When reproducing evidence coverage in Python, pass the assessment instant
as `now`. Timestamped evaluation records become available once both their
run and evaluation times have passed or equal that instant. The maximum
age includes its endpoint. Validation records with a calendar run date
become available on that UTC date. Later runs contribute neither support
nor a veto to an earlier human false-positive assessment. Reconstructing
earlier edits to a registry requires its archived snapshot.

An eligible detector-local artifact supports a probability for that
detector's observation. The Trust Map's human false-positive dimension
uses registered held-out evidence for the detector and input regime.
An ensemble probability requires separately validated calibration for
the exact ensemble definition.
