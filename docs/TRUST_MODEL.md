# Trust Model

A Trust Map describes how evidence applies to one analyzed input and the
detectors that ran on it. It records operating conditions, evidence
references, limitations, and live observations such as agreement between
detector families. Review its individual dimensions alongside the detector
observations and case provenance.
[Development contract](https://github.com/strmt7/TextForensics/blob/main/AGENTS.md) · [Report workflow](PYTHON_API.md)

## Reading a report

| Report element | What it describes |
| --- | --- |
| Native observation | The detector version, score semantics and direction, categorical verdict, and any abstention or failure. |
| Detector-local probability | A probability supported by a calibration artifact for the exact detector identity, configuration, score semantics, and input regime. |
| Consensus | A categorical result based on method-family votes. It can abstain when voting evidence is insufficient or tied. |
| Ensemble probability | A probability supported by an ensemble-specific calibration artifact and independent validation of its declared detector set. |
| Trust Map | Applicable evidence coverage, limitations, and live measurements for this input. |
| Process provenance | Evidence about the tracked document history and the artifacts referenced by the case. |

An individual detector's categorical observation and its calibrated probability
have separate requirements. When probability calibration is unavailable, the
report can still retain the native measurement, categorical verdict, and
limitations. Treat warnings and abstentions as part of the evidence.
[Calibration](CALIBRATION.md) · [Responsible use](RESPONSIBLE_USE.md)

## Coverage states

| State | Interpretation |
| --- | --- |
| `supported` | Eligible evidence supports this dimension for the observed conditions. For live dimensions, the current observations meet that dimension's criteria. |
| `partial` | A declaration or measurement is available, with limited coverage or missing prerequisites. |
| `unknown` | The report has insufficient information to establish coverage for this dimension. |
| `out_of_scope` | The input is outside the conditions supported by the assessed detector or evidence. |
| `stale` | A Trust Map v3 record needs revalidation before it can support the dimension. |

The overall state for v2 or v3 is `strong` when the map contains all
declared dimensions and every one is supported. Either language or length
being out of scope makes the result insufficient. Coverage is also
insufficient when no dimension is supported or partial. Version 2 has an
additional insufficient case when nothing is supported and at least four
dimensions are unknown. Other combinations are mixed.

### Dimensions

| Dimension | Evidence to inspect |
| --- | --- |
| `language` | Observed or declared language and qualifying language-specific records. |
| `text_length` | Word count, detector length bounds, and matched length-slice evidence. |
| `domain_genre` | The identified genre and evaluation slices that cover it. |
| `editing_revision` | The editing regime and measurements for comparable revisions. |
| `generator_scope` | The generator identifiers covered by the evaluation. |
| `human_population` | Human writing populations represented in the evidence. |
| `human_false_positive_evidence` | The measured rate and uncertainty for applicable human samples at the recorded decision rule. |
| `temporal_version_stability` | Evidence collected across the detector versions and times relevant to the report. |
| `detector_diversity` | The usable detector families and failures in this run. |
| `benign_stability` | Verdict transitions and score changes across harmless input variants. |

Detector metadata can describe the declared scope, such as a minimum
length. A declaration by itself supplies at most partial evidence
coverage. If a length or language is out of scope, review that limitation
before drawing a conclusion from the detector output.

### Benign stability

The stability assessment uses verdict ratios in the closed interval
from zero to one and finite, nonnegative native-score ranges. Numeric
ratios outside the interval are counted in
`observed.invalid_verdict_stability_count`. The dimension is unknown
if no usable ratio remains. Otherwise an invalid numeric ratio caps
it at partial. Missing or invalid native-score ranges are recorded as
`null` and also limit usable evidence to partial.

Scores stay in each detector's native units. A report preserves finite
per-probe scores when their difference is too large to represent and
records a `null` range. The Python v2 assessment accepts a finite,
nonnegative `max_native_drift` or `None` to omit the limit.

## Evidence and schema versions

- **Trust Map v3** uses a validation registry for a specific detector
  version and an assessment date. The result can use a matching
  longitudinal probe summary.
- **Trust Map v2** uses the evidence registry, exact detector identity,
  split proofs, and artifact verification. Use it when evaluating an
  existing v2 workflow or replaying a v2 report. A newly supplied
  `generated_at_utc` must be an ISO-8601 timestamp with a UTC offset.
- **Trust Map v1** is the historic capability-ledger view. Its states map
  effective capability claims to coverage for compatibility with earlier
  reports.

The capability ledger's `readable`, `tool_backed`, and `validated` tiers
distinguish documented claims, available verification tools, and claims
backed by an executed evidence artifact. A claim's effective state depends
on its validity period and whether its evidence can be verified.
[Evidence architecture](ARCHITECTURE.md) · [Case replay](OPERATIONS.md#replay-with-a-local-evidence-registry)

### Human false-positive evidence

For v3, qualifying records must match the input regime, carry held-out
test evidence with sufficient human and AI counts, and have a
non-contaminated split. Records must also be current for the measured
detector version and pass the other eligibility checks. The human
false-positive dimension checks the applicable native operating points
and uses the largest required upper confidence bound. A qualifying
record with inadequate false-positive evidence can block support.

When only one snapshot exists, temporal support is limited. Consecutive
clean full-corpus measurements for the same detector version can establish
longitudinal evidence when their provenance matches the assessed run.
[Native false-positive qualification](CALIBRATION.md#36-qualifying-native-false-positive-evidence) · [Longitudinal probes](OBSERVATORY.md)

## Inspect the current result

```python
from textforensics import build_forensic_bundle

report = build_forensic_bundle(
    "The committee reviewed the updated maintenance schedule and recorded its decision.",
    deterministic=True,
)
trust_map = report.to_dict()["trust_map"]

for row in trust_map["dimensions"]:
    print(row["dimension"], row["state"], row["reason"])
```

The Python example uses the default local report workflow. Supply the
registry and assessment inputs from the recorded case when you need
reproducible evidence context. Use the schema matching the recorded
Trust Map version when consuming an archived case.
[Schema and evidence verification](VERIFICATION.md)
