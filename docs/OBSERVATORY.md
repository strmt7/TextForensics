# Drift observatory

TextForensics compares detector behavior across repeat measurements of
known text. Use snapshots to compare two sets of observations. Use frozen
probe runs for labeled longitudinal evidence, alerts, and the temporal
coverage recorded in a Trust Map. Both workflows retain detector version,
corpus identity, and observed scope.

## Compare two snapshots

The installed package includes a small bundled drift corpus. For your own
observations, pass the same `--corpus FILE` to every command. Use the same
configured detector adapters when you want to measure repeatability.
The corpus digest binds sample IDs to text. New snapshots also record
`human_reference_sha256`, the digest of the sorted human-labeled probe
IDs. Save the original corpus alongside the snapshots to retain the
labels and text. Label aliases that identify the same human subset
produce the same reference digest.

```sh
textforensics drift snapshot --label baseline --output baseline.json
textforensics drift snapshot --label current --output current.json
textforensics drift compare baseline.json current.json --output comparison.json
```

The comparison discusses matched observations, score distributions and
verdict transitions. Read each detector's coverage and findings before
interpreting its rates. `comparable_samples` counts observations present
in both snapshots. The `probe_coverage` object records samples observed
only in the baseline (`baseline_only_samples`), only in the current
snapshot (`current_only_samples`), and in neither (`unobserved_samples`).
These three counts and the matched count sum to the corpus size. Failure
counts describe events, so repeated failures can refer to the same sample.

When matched observations are stable but some corpus items are unpaired,
the overall status is `stable_with_coverage_gaps`. With no paired
observations, there is no measured verdict flip rate. A detected shift on
the matched subset still appears in the report. `drift report --rich`
presents a terminal summary when Rich is installed. Add `--output FILE`
if you also want JSON.
[Python snapshot example](PYTHON_API.md#compare-two-drift-snapshots)

Native scores can use scales wider or narrower than probabilities.
The standardized mean difference divides the average paired change by
the pooled spread of the two score distributions before rounding the
report fields. An actual zero spread leaves
the standardized comparison unavailable. If any paired
score change exceeds the supported numeric range, the report retains
both distributions and the number of paired scores. It leaves paired
change statistics unavailable and records `unrepresentable_score_change`.
The detector status is `insufficient_evidence` unless another metric
establishes drift.

Read `human_reference.status` before using the human false-positive
comparison. `matched` means both snapshots record the loaded human
reference set. `mismatch` leaves the human false-positive counts and
rates unavailable while the score and verdict comparison can proceed.
`unverified` means a snapshot predates the digest. The historical
calculation remains available with the loaded corpus labels.

`provider_metadata` reports the recorded version and execution-mode sets
for each snapshot. Its `paired_changes` counts track changes on matched
probes, so a version rollout can be visible even when the overall version
sets agree. A lost provider version means a matched probe had a version
in the baseline and lacks that version field in the current observation.
Current remote observations without a version have their own finding.
[Resource version conventions](https://opentelemetry.io/docs/specs/semconv/resource/#version-attributes)

Python callers can pass the comparison's per-detector results to
`generate_drift_alerts()`. A detector with sufficient evidence can
produce an alert for a changed calibration artifact or supported input
conditions even when the observed scores and verdicts agree. Calibrated
probability shifts use pairs with the same calibration ID, detector
version and family, execution mode, and native score contract. Remote
observations also need matching recorded provider versions. The report
counts excluded numeric pairs in `n_incompatible_probability_pairs`
and applies the sample minimum to the remaining pairs. Use
`filter_alerts()` for exact filters and `summarize_alerts()` to count
all labels. The optional critical label affects probability-shift and
human false-positive warnings. The summary records custom labels under
`by_severity`.

## Prepare a frozen probe corpus

The [v1.0.0 corpus manifest](probe-corpus/v1.0.0/manifest.json) records 400
items across eight slices. The [corpus guide](probe-corpus/README.md) lists
the source datasets and use restrictions. An operator keeps the manifest,
`corpus.jsonl`, and `holdback.jsonl` together on the corpus host. The last
two files carry text and labels and are separate from portable run results.
Both use UTF-8 JSON Lines with one object per record. Each `item_id`
is a non-empty string. The corpus has string `text` values, and the
holdback has integer labels `0` and `1` or `null` for mixed-origin
items. End each record with LF or CRLF. Unicode line and paragraph
separators inside string values remain part of the saved text.
[JSON Lines format](https://jsonlines.org/) · [JSON string grammar](https://www.rfc-editor.org/rfc/rfc8259#section-7)

In v1, the manifest's `items_sha256` fingerprints the sorted item
metadata. In v2, it also covers `source_document_groups`, which maps
every item to a dataset-scoped group digest or `null` for unknown
lineage. The corpus and holdback digests identify their separate byte
streams in both formats. Python callers can use `load_manifest()` to
inspect the metadata and `to_dict()` to work with copies of the
provenance records.
[Build and verify a grouped corpus](probe-corpus/README.md#build-a-grouped-corpus)

Run the installed preflight on the corpus host before scoring. It checks
the manifest, both file digests, item coverage, and the text digests and
counts. It reports the verified corpus fingerprint and writes no history.

```bash
probe_corpus="$HOME/.cache/textforensics/probe-corpus/1.0.0"
textforensics drift corpus-check \
  --manifest "$probe_corpus/manifest.json" \
  --texts "$probe_corpus/corpus.jsonl" \
  --holdback "$probe_corpus/holdback.jsonl"
```

Use the fingerprint to confirm that the next command uses the intended
cohort. Exit status `0` confirms the three inputs agree. Status `3`
reports an unreadable or inconsistent input on standard error. Dataset
permissions and source lineage still need the corpus record.
`corpus-audit` reports lineage coverage from manifest metadata.

`drift run` verifies the three files together. It checks the digest again
on the exact text-file bytes it loads for scoring and on the holdback bytes
it reads after scoring. A read that differs from the manifest stops the
run before publication or registry updates. The runner joins labels
to observations after scoring and leaves mixed-origin items unlabeled for
binary metrics. History manifests contain per-item observations and metrics
bound to the measured cohort by its corpus fingerprint.
Keep histories for different versions in separate directories. A
changed corpus fingerprint starts a new comparison cohort and
requires an eligible full or event-driven baseline for comparisons.
The runner selects baselines and preceding runs from strictly earlier
observations of the same detector, corpus version, and corpus fingerprint.
Detector and provider age checks use elapsed UTC time, including fractions
of a day. Python callers can supply ISO-8601 timestamps with or without
an explicit UTC offset.

Every recorded outcome must belong to the selected probe IDs. The run
keeps missing, failed, and abstained IDs in its completeness record.
Each retained list must agree with the corresponding count when loaded.
A run with missing outcomes cannot serve as a baseline or clear a
registry demotion.

A run with numeric native scores uses `textforensics.probe-run/v1`.
A run with an unavailable native score uses `textforensics.probe-run/v2`
and records `null` for that score while retaining the verdict, probe
ID, and any calibration metadata. `drift status` can read both versions
in the same history. A scoreless outcome contributes to coverage and
verdict comparisons. A score comparison requires a native score from
both runs for that probe.
[Probe-run schema](../src/textforensics/schemas/probe-run.schema.json)

## Inspect source-group coverage

Use the frozen manifest to count group assignments before preparing a
paired analysis.

```sh
textforensics drift corpus-audit \
  --manifest "$HOME/.cache/textforensics/probe-corpus/2.0.0/manifest.json" \
  --output source-group-audit.json
```

The audit verifies the manifest and records its file digest and corpus
fingerprint. It reports items with known and unknown group assignments,
distinct known groups, and group sizes for the whole corpus and each
slice. In `group_size_histogram`, the key is the number of items in a
group and the value counts groups of that size. Slice histograms count
items within that slice. `cross_slice_groups` counts distinct groups
appearing in multiple slices. A group can contribute to several entries
in `slice_overlaps`.

The audit uses only manifest metadata and outputs aggregate counts.
V1 items are all counted as unassigned. In v2, a null assignment also
counts as unassigned. Check source lineage and the paired-inference
assumptions before using the audit to choose an operational comparison.
Python callers can pass a loaded manifest to `audit_source_groups()`
in `textforensics.probe_corpus`.
[Frozen manifest formats](probe-corpus/README.md) · [Paired alert qualification](CPU_RELEASE_HANDOFF.md#qualify-score-shift-alerts-for-paired-probes)

## Compare paired scores from saved runs

`drift paired-compare` reads native scores from two saved probe runs
and source assignments from one frozen manifest. Use the same detector
ID, detector version, and recorded provider identity for both runs.
Their corpus fingerprints and versions must match the manifest. Any
manifest file digests recorded by the runs must also match.

```sh
textforensics drift paired-compare reference-run.json current-run.json \
  --manifest "$HOME/.cache/textforensics/probe-corpus/2.0.0/manifest.json" \
  --slice human-native --slice ai-current-generator \
  --assignment-budget 999 --seed 17 --output paired-diagnostic.json
```

Choose the slice family before inspecting the scores. The comparison
checks recorded scores against the corpus and each run's scope. It
joins scores by item ID and counts missing pairs, pairs without a known
source group, and pairs with incompatible native score metadata.
A slice needs a common score scale across its eligible pairs. Groups
are the exchange units. The diagnostic enumerates all active-group
assignments when they fit the budget and otherwise uses seeded samples.
It adjusts the resulting tails over the requested slice family.
Unavailable slices retain a place in that family.

The JSON records both run IDs and file digests, the manifest file
digest, exclusions, score scale, and digests of the paired scores and
assignments used. The command exits with status `2` when every
requested slice is unavailable and still writes the diagnostic.
Confirm exchangeability under the proposed null before using the
results for qualification.
[Paired permutation methods](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html) · [Paired alert qualification](CPU_RELEASE_HANDOFF.md#qualify-score-shift-alerts-for-paired-probes)

With `jsonschema` installed, use the packaged v1 schema to check the
structure of saved diagnostics. It checks the slice status and
measurement fields, the exact or sampled seed convention, and the
paired run-file digests when present. The validator also rejects
nonfinite measurements and checks the recorded arithmetic. It checks
pair totals, assignment counts and seeds, raw tails, and the Holm
adjustment over the declared family. The comparison uses the two run
files and frozen manifest to check corpus linkage and recompute
measurements from their inputs.

```sh
textforensics schema validate --type paired-probe-diagnostic paired-diagnostic.json
```

[Paired diagnostic schema](../src/textforensics/schemas/paired-probe-diagnostic.schema.json)

### Replay a paired diagnostic

Use the saved diagnostic with the same manifest and run files. The
command checks the recorded file digests and computes the comparison
with the saved slice family, assignment budget, and seed. Replay works
with the base installation.

```sh
textforensics drift paired-verify paired-diagnostic.json reference-run.json current-run.json \
  --manifest "$HOME/.cache/textforensics/probe-corpus/2.0.0/manifest.json"
```

The JSON result records the diagnostic file digest and lists any
differing top-level fields. The report's JSON spacing and field order
can vary. Replay checks the field values and their JSON types. Exit
status `0` means the diagnostic reproduced, including when its saved
comparison was unavailable. Status `2` reports differences and status
`3` reports an input error. The command reads the stored run scores
and manifest metadata.
Sampled replay uses the recorded seed and the v1 sampler. Python's
cross-version reproducibility guarantee covers the generator's
`random()` sequence with a compatible seeder. Test sampled replay
when adding a supported Python version or changing the sampler.
[Python reproducibility notes](https://docs.python.org/3.15/library/random.html#notes-on-reproducibility)

## CLI reference

Run these commands on a machine that has the verified files in its local
cache. Use `--dry-run` first when inspecting new results before adding a
history entry or applying registry changes.

```sh
probe_corpus="$HOME/.cache/textforensics/probe-corpus/1.0.0"
probe_history="$HOME/.cache/textforensics/probe-runs/1.0.0"

textforensics drift run \
  --manifest "$probe_corpus/manifest.json" \
  --texts "$probe_corpus/corpus.jsonl" \
  --holdback "$probe_corpus/holdback.jsonl" \
  --runs-dir "$probe_history" --scope full --dry-run --output preview.json

textforensics drift status --detector-id textforensics/builtin-heuristic \
  --runs-dir "$probe_history" --as-of 2026-11-07T00:00:00Z > probe-summary.json
```

A full run without `--dry-run` writes a history manifest. Use
`--detector-id` to select an installed adapter and `--detector-version`
to require a specific version. `--scope` accepts `full`,
`monthly-attacked`, `monthly-current-generator`, and `event-driven`.
The two monthly scopes select subsets. A fully scored `full` or
`event-driven` run can establish a baseline for its current identity.

With `--dry-run --output`, the terminal prints the preview file path.
With `--dry-run` alone, it displays the summary in the terminal.
The CLI checks the optional output destination before scoring. Choose
a report filename distinct from the history directory and its
ancestors, even if those directories are still absent. A live run can
create a parent directory shared by history and the report.
If the optional export fails after publication, the CLI reports the
saved manifest path on standard error.

`drift status` writes JSON to standard output and its summary to standard
error. The default searches the corpus directories under the probe-run
cache and selects the latest corpus by parsed UTC instant. `--as-of`
sets an inclusive cutoff. An absent cache root or `--runs-dir` path
represents empty history. A file or unreadable directory at either path
returns an input error. Live and dry probe runs check their history
directory before scoring. The usual cache root is
`~/.cache/textforensics/probe-runs`. `XDG_CACHE_HOME` changes the cache
base. When `TEXTFORENSICS_DATASETS_DIR` is set, the default `probe-runs`
root is beside the dataset directory.
Supply the archived `--registry FILE` for demotions at the assessment
instant. Historical JSON identifies the supplied snapshot by registry ID
or marks `demotion_registry.status` as `unavailable`.

Live status and probe runs use the checkout's `docs/validation/registry.json`
when available. `--registry FILE` selects a different registry, including
for installed packages. History can be used without a registry. Tier 1
requires a registry to apply demotion in a live run. A dry run can inspect
Tier 1 before selecting a registry.
Remote execution requires an explicitly enabled adapter and `--allow-remote`.

| `drift run` exit status | Meaning |
| --- | --- |
| `0` | The run completed. Review the alert summary and manifest. |
| `1` | `--fail-on-tier1` was set and a Tier-1 alert fired. |
| `2` | The probe-corpus module could not be loaded. |
| `3` | An input, configuration, or optional export failed. If a live run was saved before the export failed, standard error identifies its manifest. |

### Saving drift output

Write snapshot and comparison output to separate files. The snapshot
commands reserve their source corpus and any input snapshots. The runner
reserves its manifest, text, holdback, registry, and `run-*.json` history
namespace. An output that resolves to one of these paths returns status
`3`, including a symbolic link to a reserved path. A dry run can export
its manifest to a separate file.

## Read the measurements and alerts

`perform_probe_run()` and `compute_run_metrics()` use UTC for run times
and calibration age. Python datetimes and calibration timestamp strings
without an offset are interpreted as UTC. Offset-aware inputs retain
their represented instant when converted. An invalid run time fails
before scoring or saving history.

The Python runner and metric calculator use the same integer label
contract as the holdback file parser. Booleans, floats, and numeric
strings cannot stand for labels. An unrecognized snapshot verdict is
not a successful decision; completeness calculation raises rather than
counting it. Manifest review also requires integer word and character
counts when callers construct Python records directly, and alerts
must carry the integer tiers 1, 2 or 3.


A probe contributes to score shift only when both the reference and the
current observation have a native score for its ID. `score_shift.n_paired`
counts those IDs. With a baseline and zero scored pairs, score shift is
unavailable. Each measured pair must share a recorded direction and
range, when declared, and both scores must fit within that range. The
optional `n_incompatible_score_pairs` field counts exclusions. A slice
with several remaining score scales has no pooled score shift. The run's
coverage and abstention counts still describe all recorded observations.

| Measurement | What qualifies it |
| --- | --- |
| Score shift | Kolmogorov–Smirnov (KS) and population stability index (PSI) use the same probe IDs with scores in both runs. A shift alert needs at least 50 scored pairs. |
| Verdict flips | Wilson intervals and transitions report paired verdicts. The human-to-AI escalation uses paired human-labeled items on human slices. |
| Calibration drift | Expected calibration error (ECE), Brier score, and calibration changes use the detector's calibrated probabilities when present. |
| Human false-positive rate | AI-like verdicts on human-labeled observations count as false positives. The demotion rule requires at least 100 human observations in the slice. |
| TPR at 1% FPR | A diagnostic for the edited-AI slices that uses human scores as its negative comparison group. |
| Provider and detector revision | Changes are recorded with their current and previous metadata and the elapsed measurement time. |
| Coverage gaps | Each run records unavailable MMD and conformal coverage measurements. |

The edited-AI diagnostic reports the ROC cutoff at its original native
precision. With an inclusive comparison, even the next float beyond a
tied score can change which items are flagged. When the no-positive ROC
point lies beyond the finite score scale, `threshold` is `null` and
`threshold_reason` explains the endpoint. Both rates are then zero.
Use the recorded score direction when reproducing a finite cutoff.
[ROC endpoints](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.roc_curve.html) · [JSON numbers](https://www.rfc-editor.org/rfc/rfc8259.html#section-6)

- **Tier 3 records a score shift.** PSI above `0.20`, or KS effect size at
  least `0.10` with Holm-adjusted `p < 0.05`, records a first breach for
  the pairwise comparison.
- **Tier 2 calls for review.** Repeated shift breaches, a flip rate over
  `1%` with a positive Wilson lower bound and enough pairs, or an ECE
  increase over `0.05` can add a watch. An under-sampled version change can
  also add a watch.
- **Tier 1 demotes registry records.** The rules cover claimable human FPR
  with a Wilson lower bound above the configured ceiling (default `0.05`),
  human-to-AI flips above `5%` on adequately paired human slices, and an
  adequately sampled detector or provider change after a gap over seven
  days. A detector change with no prior timestamp can also qualify when
  sufficiently sampled. The change applies at the detector level.

Use the manifest thresholds, counts and limitations to audit each alert.
A clean supported `full` run can clear a demotion applied by this
observatory. Retain the saved evidence for each decision.
[Metric and alert implementation](../src/textforensics/probe_runs.py)

### Interpret human false-positive rates

When comparing snapshots, the human false-positive increase is the
difference in false-positive counts divided by the shared matched human
sample count. A positive change at the configured cutoff qualifies for
an alert when the sample floors are met. Calculating the ratio once
avoids cancellation in separate rate approximations.
[Python floating-point arithmetic](https://docs.python.org/3.15/tutorial/floatingpoint.html)

The 100-observation floor controls eligibility for the observatory's
human-FPR demotion rule. The denominator counts present human-labeled
observations, including recorded abstentions. The rule compares the
calculated lower Wilson bound with the configured ceiling. JSON reports
retain both interval bounds at their calculated precision. With zero false
positives in 100 independent human observations, the upper bound of
a two-sided 95% Wilson interval is 3.70%. It takes 381 independent
observations with zero false positives to bring that bound to 1% or lower.

The release procedure uses prespecified independent human sources and a
separate confidence policy that accounts for the planned checks across
slices. Record the observed denominator and interval when reporting a
measured FPR.
[NIST Wilson interval](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm) · [Release qualification sample sizes](CALIBRATION.md#minimum-sample-sizes-for-the-false-positive-check)

### Interpret score-shift and verdict intervals

The KS distance measures the largest gap between the two cumulative score
distributions. The observatory's approximate KS p-value uses the independent
two-sample calculation. Treat it as a screening diagnostic because repeat
scores for the same item are paired. Holm–Bonferroni adjusts the raw p-values
before rounding the report fields. A statistic near an alert cutoff retains
its calculated precision when rounding would land on the cutoff. The overall
score shift can report `screening_only` for an unadjusted KS signal. A KS
alert requires an eligible slice with a Holm-adjusted result. The Wilson
intervals reported with observed verdict rates assume independent trials.
Related source items can reduce the effective sample size. Verdict flip rates keep their calculated precision
at the alert cutoff. `calibration.ece_increase` measures the change on the
same labeled items before rounding the two displayed ECE values.
[Two-sample KS](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ks_2samp.html) · [Wilson intervals](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html) · [Holm adjustment](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html)

For a separate analysis with matched scores and verified source groups,
the Python API can evaluate the observed distance under group-level
run-label exchanges. Record the justification for exchangeability
alongside the result.
[Paired KS diagnostic](PYTHON_API.md#compare-paired-scores-with-known-source-groups)

```python
from textforensics.probe_metrics import flip_summary, ks_statistic

distance = ks_statistic([0.1, 0.3, 0.5], [0.2, 0.6, 0.7])
assert 0.0 <= distance <= 1.0
flips = flip_summary(
    ["human_like", "abstain", "ai_like"],
    ["ai_like", "human_like", "ai_like"],
)
assert flips["n"] == 3
assert flips["human_to_ai"] == 1
assert flips["from_abstain"] == 1
```

In the example, `human_to_ai` describes a verdict transition. It can count
toward a human false-positive result when the item's held-back label is human.

## Monitor live detector health

`DetectorHealthMonitor` records latency, error flags for individual calls,
scores, and requests. Its alert history is bounded. An observation can carry
its original timestamp, and throughput counts requests in the preceding
minute by that timestamp. `get_all_alerts(since=...)` uses an inclusive UTC
instant. It interprets a datetime without a time zone as UTC.

Reports, alert callbacks, and alert lookups receive copies of observation
metadata. Changes made by a consumer apply to that copy. Call
`check_detector_health()` on the high-level monitor for state and score,
or `get_detector_health()` when you need the retained measurements and alerts.

```python
from datetime import UTC, datetime, timedelta

from textforensics.observatory import create_health_monitor

monitor = create_health_monitor(max_history=60)
detector_id = "example/local-review"
now = datetime.now(UTC)
request_at = now - timedelta(seconds=90)
monitor.record_request(detector_id, timestamp=request_at)
monitor.record_latency(detector_id, 125.0, timestamp=now)

report = monitor.get_report(detector_id)
assert report.metrics["request_timestamp"][0].timestamp == request_at.isoformat()
assert report.metadata["last_observation_at"] == now.isoformat()
assert monitor.get_all_alerts(since=now)[0].metric_value == 0.0
```

The recorded request is outside the throughput window, so the example
produces a zero-throughput alert. The report lists any checks that lack
sufficient fresh observations. The score entropy check requires ten
fresh scores on the zero-to-one scale. Other finite scores are retained
for inspection. Live operational health describes the recorded events.
Corpus-level verdict stability and false-positive evidence come from
scheduled probe runs.

Each call to `get_report()` takes a fresh snapshot. A report that you keep
for comparison retains its state, observation list, and alerts after
later measurements and reads. The health score and the list of checks
awaiting observations share one freshness cutoff per report.

| Check | Warning | Critical |
| --- | ---: | ---: |
| Latency P95 | At least 3 seconds | At least 10 seconds |
| Error rate | At least 5% | At least 10% |
| Score entropy ratio | At most 0.5 | At most 0.3 |
| Request throughput | Below 0.5 requests per second | At most 0.1 requests per second |

Critical thresholds take precedence. The latency check uses the largest
sample until there are at least 20 measurements. The monitor marks health
`unknown` when no check has enough fresh measurements. A `healthy` report
can still list checks awaiting observations.

A custom `HealthCheck` evaluates one source metric series. Its function
returns a pass flag and a measured value after the check has its minimum
number of observations. If that function returns a failure, the check
classifies the value against its warning and critical thresholds. Choose
the units and direction for both thresholds. Set `inverted=True` when
lower measurements indicate worse health.
[Python report example](PYTHON_API.md#save-a-live-detector-health-report)

Saved health reports use UTF-8 JSON and require finite numbers throughout,
including in metadata. They use the shared artifact limit of 100 levels
of JSON nesting. A failed save leaves any prior report file intact.
Loading invalid numbers or malformed measurements returns no report.
[JSON number grammar](https://www.rfc-editor.org/rfc/rfc8259#section-6)

### Record one detector result

Use the result monitor when the latency, score, and call outcome come
from the same detector invocation. It assigns one observation time to the
available measurements and checks health after recording the result.

```python
from textforensics.observatory import create_detector_health_monitor

monitor = create_detector_health_monitor(max_history=60)
monitor.record_detector_result("example/local-review", 125.0, score=0.42)
report = monitor.get_detector_health("example/local-review")
assert report.metrics["error"][0].value == 0.0
assert {series[0].timestamp for series in report.metrics.values()} == {report.last_updated}
```

Call `record_detector_result` on success and failure so the error rate
includes all calls. Supply `is_error=True` for failures and omit `score`
when unavailable. An optional alert callback can read the complete
result and its retained alerts. If the callback raises, its exception
reaches the caller after the monitoring history has been updated.

The operational baseline belongs to the uninterrupted detector and
provider history on the frozen corpus. After an identity change, a
partial or incomplete run reports the measurements available for its
scope. The next complete full or event-driven run establishes the new
baseline, even when the detector or provider has returned to an earlier
version. When an identity change shares an instant with other runs, the
new baseline starts with an observation strictly after that instant.
Snapshot observations retain the provider version from the detector's
response when available and use its configured declaration otherwise.
If the observations disagree about their provider version, the probe
stops before opening the holdback labels or publishing a run.

The registry update checks the saved history while holding the registry's
writer lock. A complete full run without a Tier-1 alert can clear earlier
demotions. A Tier-1 alert at the same or a later instant takes precedence.
When an older run reports a Tier-1 alert after a later complete full run
without a Tier-1 alert has been saved, the older alert stays in its archived
run. In both cases the demotion result records why the registry retained
its existing state. These checks use the same detector's records in the
selected run history directory.

## Trust Map threading

Pass the result of `probe_runs.summarize_longitudinal` as `longitudinal`
to `derive_trust_map`, or pass it to the report builder with its validation
registry and selected detector. The detector ID and version, corpus
fingerprint, and assessment instant must agree. Two consecutive clean,
fully scored `full` runs at distinct UTC instants in the same detector,
provider and corpus history can support `temporal_version_stability`.
The summary retains one clean run ID per instant and counts all archived
runs in the current history. A watch and stale validation records carry
their own evidence and limitations. Use the observation span and the
recorded operating conditions to interpret that history.
[NIST measurement process guidance](https://www.itl.nist.gov/div898/handbook/mpc/section2/mpc222.htm)

Histories use parsed UTC instants and distinct run IDs. A Tier-1 or Tier-2
alert or incomplete full run at the same instant prevents that group from counting
as recovery. After a detector, provider or corpus change at a shared
instant, only strictly later observations can establish the new history.
[Trust Model](TRUST_MODEL.md)

## Scheduling and records

The [observatory workflow](../.github/workflows/observatory.yml) schedules
monthly subsets and quarterly full runs at 03:00 UTC on the first day of
the relevant month. Select `event-driven` for a full probe after a version
change. Use the January full run to review the year's evidence and
whether the frozen cohort still represents the declared use case.

Run `drift corpus-check` on the corpus host, then use the configured cache
paths or an equivalent scheduler for the scored run. The GitHub workflow's
machinery check uses synthetic data. An automatic schedule with an unavailable corpus
records `skipped`. A manual dispatch with an unavailable corpus records
`skipped` and exits with an error so the request is visible.

The scheduled job exports only its own probe manifests and keeps previous
runs in the history directory for comparison. `probe-status.json` states
how many expected manifests that job wrote. A Tier-1 alert can fail the job
while its completed manifest remains available. The uploaded artifacts
are retained for 90 days. Keep an independent copy of the exact history
and corpus identity for longer comparisons.

The `textforensics.probe-run/v1` manifest includes run and baseline IDs,
corpus fingerprint, detector version, provider metadata, metric thresholds,
observations, coverage, alerts and limits. `code_sha` records the verified
package or checkout revision when available. Choose the supported evidence
scope using the actual per-slice counts and current detector version.
[Probe-run schema](../src/textforensics/schemas/probe-run.schema.json)
