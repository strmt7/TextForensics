# Competitive evidence and comparison protocol

Review date: 2026-12-05. This is a documented capability comparison, not a
detector leaderboard, market claim, or release approval. TextForensics is an
audit layer for heterogeneous observations; its default diagnostic is not a
qualified universal classifier. The current worst-slice human false-positive
rate is **unknown**. See the [evidence report card](evidence/report-card.md)
and [CPU handoff](CPU_RELEASE_HANDOFF.md).

## Comparator strengths and evidence

The following comparison deliberately includes systems that overlap with
TextForensics, rather than assuming an absence of competing capabilities.
The source column identifies public documentation or a published study;
no competitor detector model or service was executed. A bounded run of
one comparator's score-evaluation code is reported below. A missing
documented capability is **not evidence that it is absent**.

| System | Capabilities established by its own documentation or study | Comparison to investigate |
|---|---|---|
| [AITextJury](https://github.com/YiCQi/AITextJury) | Extensible local detector workbench, individual raw scores and directions, calibration rows, uncertainty intervals, learned fusion, conformal decision rules, thin-evidence abstention, and language-sliced evaluation. | Direct open-source comparator for detector composition and calibration. Compare exact held-out identity binding, source-group study registration, failure accounting, and saved longitudinal replay. |
| [Houtini AI Detect](https://github.com/houtini-ai/ai-detect) | Local DeBERTa-based detection after model download, sentence diagnostics, CLI and MCP. | Compare diagnostic explanation and local resource cost. The README's ranking statement is not an independently reproduced result. |
| [lucadagati/ai-text-detector](https://github.com/lucadagati/ai-text-detector/blob/main/bench/RESULTS.md) | Domain-focused evaluation; published October 2026 protocol splits by paper (60% training, 15% calibration, 25% test), freezes thresholds, and reports transfer and ensemble limitations. | Compare academic-source grouping and localization on the same independently sampled papers. Paper-level splitting is already a competitive baseline, not a unique TextForensics feature. |
| [GPTZero](https://docs.gptzero.me/api-reference/) | Document detection and sentence pattern explanations through its API; [Writing Report](https://support.gptzero.me/articles/7001890416-what-is-the-google-docs-writing-report-for-origin) provides Google Docs writing replay. | Compare review accuracy, distinction between observed process and inferred text signals, offline interoperability, and preservation of unsupported evidence. Process history itself is not unique to TextForensics. |
| [Pangram](https://www.pangram.com/blog/v3-api-migration-guide) | API v3 documents human, assisted, and generated fractions, plus window-level categories and confidence. Its [October 2026 evaluation](https://www.pangram.com/blog/is-pangram-accurate) reports Pangram 4.1 performance by domain, generator, writing population and length. | Compare document and segment decisions under the same class definition, sample unit, fixed version, and FPR budget; use provider-native outputs rather than converting confidence into probabilities. |
| [ExaGPT](https://aclanthology.org/2026.findings-acl.380/) | ACL Findings 2026 research detector retrieves similar human/machine spans to explain predictions; includes a human review study and controlled detector experiments. | Compare evidence interpretation with reviewers, not just detector score. A retrieval-supported explanation and a score-sensitivity attribution answer different questions. |

TextForensics' differentiating **combination** is a local-first audit
workflow that connects observations, calibrated semantics, a supplied
evidence registry, independently assessed input conditions, explicit
missingness, frozen paired comparisons, and portable reports. The research
review did not establish that the other systems provide the complete same
workflow. It also did not establish that they cannot. Avoid awarding
arbitrary points for feature counts or treating proprietary internal
implementation details as absent.

### Quantitative context from published studies

- Pangram's October 2026 vendor evaluation reports an observed 0.009%
  human-document FPR (781,981 documents) and a 0.365% machine-document FNR
  (520,000 documents). Its definition counts any incorrectly classified
  fraction as a document error. These are substantial vendor results, not
  an independent comparison with TextForensics or a population guarantee.
  [Source](https://www.pangram.com/blog/is-pangram-accurate)
- Van Vlasselaer, Van Droogenbroeck and Spruyt (2026) compared four
  commercial tools on 160 controlled academic documents, across four
  human/generated/mixed conditions. Pangram performed best in that
  experiment. Their subsequent 1,163 theses had no known authorship
  ground truth; their flag rate is **not** an FPR. Read the corrected
  published article when replicating the design.
  [International Journal for Educational Integrity](https://link.springer.com/article/10.1007/s40979-026-00226-w)
- In Stowe and Patil's LREC 2026 evaluation, model rankings varied
  with dataset and metric, including on novel creative human writing.
  [Paper](https://aclanthology.org/2026.lrec-1.329/)
- Koike et al. report up to 37 percentage points of accuracy improvement
  over prior interpretable approaches at a 1% FPR in their ExaGPT
  experiments. That is specific to their evaluated baselines and study,
  not a comparison with this project.
  [ACL Findings](https://aclanthology.org/2026.findings-acl.380/)
- Kalashnikova et al. (LREC 2026) analyzed 7,943 screened
  annotations from 214 participants on 500 texts across ten genres.
  They report approximately 59% unaided human accuracy and 88%
  accuracy for the two automated tools on their particular test
  distribution. This motivates a separate human-review comparator;
  it does not establish detector performance on other populations
  or the utility of TextForensics.
  [TURING study](https://aclanthology.org/2026.lrec-1.355/)
- The October 2026 artifact-reliance study reports 20–27% of correct
  decisions reversing for one public detector after reformatting
  generated abstracts. Their example is a motivation for matched
  presentation controls, not a detector-bypass feature.
  [DocInsights](https://aclanthology.org/2026.docinsights-1.13/)

The broader [research review](RESEARCH.md) links these methodological
concerns to implemented workflows and existing exploratory artifacts.
[RAID](https://github.com/liamdugan/raid), DetectRL and M4 remain
candidate benchmark families; source-group and training overlap checks
still matter even for public benchmarks.

## Engineering capabilities that can be independently checked

Each row names an observable outcome and a concrete executable regression
rather than an assertion of marketing superiority. Tests use controlled
fixtures and do not establish real-world detection accuracy.

| Audit axis | Observable acceptance behavior | Reproducible test module |
|---|---|---|
| Probability semantics | Exact inference identity can be eligible; changed version/provider/model/config/regime cannot silently inherit the probability. Saved counts, method parameters and range bounds retain constructor validation. | [Calibration](../tests/test_calibration.py) |
| Independent operating point | Reject a linked source group or incomplete pair before measurement; register and preflight a family, and reproduce its passed, unmet or incomplete outcomes. | [Native study](../tests/test_native_study.py), [assessment](../tests/test_native_assessment.py) |
| Drift with denominators | A comparison retains unavailable slices, scoreless outcomes and incomparable score scales; source-group pairing and family adjustment remain visible. | [Paired probe](../tests/test_paired_probe.py) |
| Localization and uncertainty | Compare half-open source ranges at exact IoU thresholds; preserve unsupported conditions as withheld instead of classifying them as mixed authorship. | [Span evaluation](../tests/test_span_evaluation.py), [mixed origin](../tests/test_mixed_origin.py) |
| Interface parity | Preserve the same input declaration and evidence context through Python, HTTP, browser and MCP. | [Report conditions](../tests/test_report_conditions.py) |
| Writing-process evidence | Combine distinct Git and DOCX exports reproducibly, independently of detector inference; preserve the observation limits. | [Process provenance](../tests/test_process_provenance.py) |

For a compact CPU-only replay of these capabilities, run from a clean
checkout with the locked development dependencies installed:

```bash
python -m pytest -q \
  tests/test_calibration.py::TestInferenceIdentityAuditW2 \
  tests/test_calibration.py::test_calibration_reader_does_not_coerce_invalid_sample_counts \
  tests/test_native_study.py::test_prepare_slice_plan_rejects_invalid_holdout_design \
  tests/test_native_study.py::test_study_feasibility_matches_perfect_assessment \
  tests/test_native_study.py::test_family_reproduces_each_scientific_outcome \
  tests/test_native_study.py::test_family_plan_check_preserves_missing_extra_duplicate_and_changed_plan_statuses \
  tests/test_paired_probe.py::test_saved_comparison_counts_exclusions_and_retains_unavailable_slice_in_holm_family \
  tests/test_paired_probe.py::test_saved_comparison_counts_scoreless_outcomes_as_missing_score_pairs \
  tests/test_span_evaluation.py::test_exact_overlap_and_match_counts_against_exhaustive_small_ranges \
  tests/test_mixed_origin.py::MixedOriginLogicTest::test_uncovered_regime_withholds \
  tests/test_report_conditions.py \
  tests/test_process_provenance.py::test_process_report_combines_distinct_exports_by_digest
```

At implementation `8136f77`, the exact selection returned **46 passed**
on CPU. That includes fixture and parametrized outcomes, not 46 independent
scientific samples.

A useful quantitative engineering advantage would be a higher fraction of
these tasks completed correctly, with independently rerunnable inputs and
fewer incorrect interpretations, than a specified competitor version.
The suite establishes the TextForensics side of those tasks. It does not
establish a comparative advantage without equivalent comparator execution.

## Executed CPU comparison: attempted versus scored denominators

This is an actual synthetic **measurement-contract** comparison, separate
from classification accuracy. It calls the public source APIs, not
the competitor's CLI, GUI, or detector models.

- TextForensics source: `d9a39df2420e4d009a340b49d949f0e9f9096df5`.
- AITextJury source: [pinned evaluation module](https://github.com/YiCQi/AITextJury/blob/7f4893aeb173430abc5232a83d920ce0c637c1fb/apps/api/aitextjury/evidence.py).
- Both were run with Python 3.12.14 on CPU; NumPy 2.3.5 supported the
  comparator's score evaluator. No external model, API calls, or real
  writing was used. The two executions returned identical JSON bytes.
- The fixture contains 500 unique synthetic source pairs: 500 human
  reference endpoints, 500 AI reference endpoints. Exactly 25 pairs
  have scores; the scores are intentionally perfectly separated.
  The remaining 475 pairs have no scores. A constant-score roster
  includes all 1,000 endpoints in the comparator's sample table.
- TextForensics measures the same scored outcomes twice: once treating
  the remaining endpoints as observed abstentions, and once as failed
  observations. Both use a predeclared 1% human FPR ceiling, 80%
  AI recall and 80% class-specific decision coverage.

| Recorded outcome | AITextJury score evaluator (common score table) | TextForensics: abstentions | TextForensics: failures |
|---|---:|---:|---:|
| Total roster or attempted endpoints | 1,000 roster | 1,000 attempted | 1,000 attempted |
| Candidate scored / decided endpoints | 50 scored | 50 decided | 50 decided |
| Candidate ranking AUROC | 1.0 | Not requested | Not requested |
| Ranking TPR at target 1% FPR | 1.0; FPR resolution 0.04 | Not the same measurement | Not the same measurement |
| AI recall across all 500 reference endpoints | Not the scored-row metric | 25/500 = 5% | Unavailable in incomplete assessment |
| Class-specific decision coverage | Derivable from scored counts and roster | 25/500 = 5% for each class | 25/500 = 5% for each class |
| Missing outcome accounting | 950 endpoints without candidate scores | 950 observed abstentions | 950 failed observations |
| Preregistered operating-point outcome | Not part of this evaluation API | `criteria_not_met` | `incomplete` |

AITextJury reports the sample roster, candidate row count, human count,
FPR resolution, and `unreliable=false` for this particular score row.
Its ranking statistic is correct on the 50 scored endpoints. Neither its
AUROC nor its score-row TPR is a claim about 1,000 categorical decisions.
TextForensics' native study records the full attempt denominator
(20 times the scored-row count), distinguishes the two missing outcome
types, and withholds qualification in both cases. This is a concrete
differentiation in the tested assessment interface. It does not establish
what other AITextJury surfaces can do, or superiority in detector accuracy,
classification speed, or reviewer decisions.

The [small JSON result](../benchmarks/audit-denominators/results.json)
contains all counts, decision-coverage intervals, assessment outcomes and
test denominators. The [reproduction script](../scripts/reproduce_audit_denominators.py)
runs the source evaluator only from an explicitly supplied clean local
checkout. The normal regression
[test](../tests/test_audit_denominator_reproduction.py) exercises the
TextForensics side without installing or importing the competitor.

To rerun: use a separate scratch directory for AITextJury at the cited
revision, and a Python environment with NumPy 2.3.5. From a clean
TextForensics checkout at the recorded revision:

```bash
PYTHONPATH="$PWD/src" python scripts/reproduce_audit_denominators.py \
  /path/to/AITextJury \
  --comparator-revision 7f4893aeb173430abc5232a83d920ce0c637c1fb
```

The script checks both source identities and prints the structured result.
NumPy is only required for this optional comparator experiment, not the
TextForensics core or its ordinary regression suite.

## Preregistered head-to-head protocol proposal

Use this before advertising a quantified advantage. The thresholds below
are proposed **study criteria**, not measured results. Do not adjust them
after seeing holdout outcomes.

1. **Scope and identity.** Compare separately (a) fixed local/open
   classifiers; (b) provider APIs if explicitly authorized; and (c)
   end-to-end reviewer workflows. Register version/checkpoint, detector
   configuration, native decision policy, score direction, software
   identity, timestamp, and any remote service revision. Record when a
   version cannot be pinned. Do not treat a changed service as the same
   instrument or send unapproved text to a remote system.
2. **Sampling and partitions.** Predefine six or more deployment-relevant
   slices spanning language, domain, text length, human writing
   population, generator families and editorial regime. Split by original
   source before fitting, retain derivative and excerpt links, and freeze
   development and evaluation files. Ensure the evaluation source groups
   are independently sampled for the intended inferential population;
   deduplication alone does not establish independence. Use a separate
   localization cohort with reliable human annotation and a representation
   identifier. Assess right/permission to use all source materials.
3. **Feasibility and error policy.** For paired native studies, register
   all slice plans. Run the score-free feasibility check before scoring.
   For example, for six slices, familywise alpha 0.05 and a human FPR
   ceiling of 1%, TextForensics' four one-sided exact tests per slice
   use alpha/(4 × 6). Even **zero** false positives require at least
   615 independent human endpoints per slice to pass that single
   FPR check. A 0.1% ceiling requires 6,171 endpoints. The exact
   zero-event minimum is
   `ceil(log(alpha / (4 * slices)) / log(1 - ceiling))`.
   Recall and two class-specific decision-coverage criteria may require
   more pairs; power for nonzero error requires separate planning.
   The [native study guide](CALIBRATION.md#checking-a-predeclared-operating-point)
   specifies the implemented tests; a best-case feasibility result is not
   sufficient evidence to pass.
4. **Evaluate the same policy and denominator.** Fix operating thresholds
   on development data only; categorical-only adapters use the native rule
   and retain its observed abstention and error states. For each slice,
   report all attempted human/AI counts, false positives, true positives,
   failures, abstentions, exact or justified group-aware intervals,
   recall at the declared FPR, coverage and selective risk. Report
   AUROC/AUPRC only when scores are comparable and Brier/ECE only for
   documented calibrated probabilities. Never silently equate an
   AI-assisted fraction with a probability or infer rates from unavailable
   observations. Keep mixed-origin outcomes separate from binary endpoints.
5. **Decision criteria.** Require a preregistered FPR ceiling,
   minimum AI recall, and minimum class-specific coverage on *every*
   material release slice, with familywise error controlled across
   criteria. Compare paired error differences by source group, with
   confidence intervals for effect sizes; report ties and inconclusive
   results. Demonstrate improvements of a meaningful prespecified size
   (for example, 5 percentage points of AI recall at the same FPR bound
   and coverage floor) rather than optimizing a test-set threshold.
   Where the comparator cannot attain a particular fixed operating point,
   report it as unavailable, not as zero performance.
6. **Operational comparison.** Measure repeated cold and warm CPU/GPU
   inference on the same hardware context, separately from remote latency.
   Record p50/p95 end-to-end latency, peak RSS, peak GPU memory if applicable,
   throughput, download/model sizes, and cost per 1,000 attempted
   documents. For reviewers, compare unaided inspection, a conventional
   detector presentation, and the audit workspace. Keep underlying
   detector observations fixed between the latter two conditions so an
   interface effect is not mistaken for a classifier effect. Randomize
   or counterbalance matched tasks across presentation orders; measure
   correct evidence interpretation, recognition of unknowns, review
   time, and inappropriate definitive authorship judgments. A trained detector's classification rate and a reviewer
   workflow's utility are separate outcomes. Prespecify meaningful
   differences (e.g., 20% lower median review time at no increase in
   incorrect confident judgments) before collecting data.
7. **Archive and replicate.** Save plans, exact split fingerprints,
   per-item observations, bounded aggregate outputs, analysis code and
   environment, and family verification. Use source-held-out replication
   for any superiority claim, with versions/timestamps and data-access
   terms. Keep nonreproducible vendor figures clearly labeled. Do not
   promote a draft evidence record, claim release readiness, or change
   the report card without satisfying the evidence gates.

The existing [Python workflow](PYTHON_API.md#replay-a-paired-operating-point-assessment)
and [benchmarking rules](BENCHMARKING.md) support the local study.
The remaining empirical work needs independently licensed cohorts,
owner-selected detector/model revisions, and the planned GPU evaluation.
Use the CPU-only fixture replay independently of those qualifications.
