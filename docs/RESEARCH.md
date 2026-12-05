# Research map

This file records the external evidence for TextForensics' evaluation
and deployment design. The December 2026 review combines published
work, dated preprints, and primary technical specifications. TextForensics
performance claims require its own versioned runs.

## Findings from the December 2026 review

| Evidence | Implication for TextForensics |
|---|---|
| NIST AI 700-1 studies human and generated summaries tied to source articles. Its discriminator evaluation reports ranking, probability quality, and results by generator. [NIST, June 2025](https://doi.org/10.6028/NIST.AI.700-1) | Keep source-related records together across splits. Report discrimination and probability calibration independently. The summary domain supplies a specific evaluation setting. |
| The 2025 NAACL study tested seven detectors under unseen conditions and found settings where recall at 1% FPR fell to zero. [Tufts et al.](https://aclanthology.org/2025.findings-naacl.271/) | Evaluate at the operational false-positive ceiling. Save paired recall, human observations, confidence intervals, and the dataset slice. |
| The 2026 WATTLE study links generated records to the original human webpages. Performance on the realistic web rewrites was weaker than on the study's standard evaluation. [Chernikov et al.](https://aclanthology.org/2026.wac-1.25/) | Group by the original document. Keep direct generation and rewritten source material in separately reported regimes. |
| The 2026 formatting study found strong within-benchmark signals from formatting and document structure across RAID, M4, and its NYT benchmark. Cross-benchmark transfer varied, and paragraph normalization changed some measured detector scores. [Dutta Chowdhury et al.](https://aclanthology.org/2026.findings-emnlp.1051/) | Inspect corpus assembly and record the input representation. Measure format sensitivity on matched sources, track coverage and human false positives, and confirm transfer on unseen sources. |
| An EMNLP 2026 study evaluated complete evidence interfaces in a controlled user study on unedited English texts across three domains and four generators. It distinguishes detector correctness from how people inspect evidence and decide. [Li et al.](https://aclanthology.org/2026.findings-emnlp.1539/) | Evaluate whether reviewers can find the applicable evidence, see uncertainty, and defer decisions when coverage is inadequate. The study's result concerns its complete detector and interface package. |
| A July 2026 preprint found that a standard fine-tuned RoBERTa was competitive in-domain and degraded under generator or domain shift. [Shen et al., preprint v1](https://arxiv.org/abs/2607.03680v1) | Include a simple, matched-data baseline in any future GPU qualification. Keep held-out domains and generators separate from development. |
| An October 2026 EMNLP study reports efficient out-of-domain detection with logistic regression on frozen language-model activations. The authors do not establish a universal direction or qualify dedicated fine-grained editing detection. [Quaremba et al.](https://aclanthology.org/2026.emnlp-main.1352/) · [Limitations](https://aclanthology.org/2026.emnlp-main.1352.pdf#page=9) | Consider a frozen-representation linear probe as an optional owner-selected comparator to a simple fine-tuned baseline. Pin the encoder, pooling and precision, and requalify the detector on independent sources, lengths and unseen regimes. Do not treat the projection as authorship probability or localization evidence. |
| ACL 2025 reports false-positive control through multiscaled conformal calibration in its evaluation. A November 2026 preprint analyzes length-conditioned calibration and abstention with exchangeable calibration and test passages. [Zhu et al.](https://aclanthology.org/2025.acl-long.601/) · [Janga and Zhan, preprint v1](https://arxiv.org/abs/2611.10901v1) | Measure coverage and false positives by length. Document the assumptions of a calibration guarantee and preserve an unknown state for unqualified regimes. |
| A July 2026 matched-authorship preprint evaluates direct generation and AI rewriting under separate provenance labels at a fixed human FPR. [ARB, preprint v1](https://arxiv.org/abs/2607.29539v1) | Record what changed during editing and which source document it came from. Report mixed-origin evidence separately from document-level binary rates. |

The ongoing 2026 NIST GenAI Text discriminator track specifies separate
measures for ranking, probability quality and audience believability.
TextForensics likewise needs distinct outcomes for ranking quality,
calibrated probability and the categorical detector decision. The CPU
OpAI-Bench follow-up measures the last of those at the built-in adapter's
native rule. The NIST evaluation plan specifies separate development
and test resources and requires teams to finish tuning before submission.
TextForensics binds its paired measurement to the previously saved detector
identity, input profile, and split digests.
[NIST 2026 evaluation plan](https://ai-challenges.nist.gov/uassets/GenAI_Text2026_Evalplan.pdf#page=9) · [CPU follow-up](CALIBRATION.md#follow-up-on-512-previously-unused-sources)

On December 5, the official platform still marked the challenge as ongoing.
The published schedule identified December 2026 as the dry-run close.
[NIST challenge status](https://ai-challenges.nist.gov/challenges/4) · [Evaluation schedule](https://ai-challenges.nist.gov/uassets/GenAI_Text2026_Evalplan.pdf#page=10)

### Operating-point evidence

Li and colleagues evaluate a training-based decision rule with a predicted
threshold for each input. The paper reports improvements in its experimental
settings and identifies paired training data and added inference cost among
its limitations. For TextForensics, any future context-dependent decision
rule should have a distinct versioned configuration, prespecified fit
procedure, source-group held-out evaluation, and latency measurement.
The release evidence must describe the exact rule that was evaluated.
[Li et al., EMNLP, October 2026](https://aclanthology.org/2026.emnlp-main.1649/) · [Paper, limitations and discussion](https://aclanthology.org/2026.emnlp-main.1649.pdf#page=9)

The 2025 TOP Guidelines distinguish study registration from the analysis
plan and list computational transparency as a separate verification practice.
TextForensics checks the planned detector and split identities before
measurement, then uses the saved settings for assessment and replay.
Keep the independently dated study
record with the exact plan and assessment for each prespecified slice.
OSF provides a preregistration template for studies using existing data.
[TOP Guidelines](https://www.cos.io/initiatives/top-guidelines) · [OSF preregistration guidance](https://help.osf.io/article/330-registrations) · [Study plan and replay](CALIBRATION.md#replaying-against-a-predeclared-study-plan)

TOP's Results Transparency practice compares a study's reported results
with the registered research practices to assess selective reporting.
OSF preserves the version of each registered file when a project file is
updated. Prepare the family registration from those exact plan files and
use it to check the plan file again before measurement and assessment.
The family verifier retains every registered slice and records missing or
unreproduced results alongside reproduced ones. Reviewers establish when
the family was registered from the separately retained dated record.
[TOP Results Transparency](https://www.cos.io/initiatives/top-guidelines) · [OSF registered files](https://help.osf.io/article/387-files) · [Family replay](CALIBRATION.md#verifying-a-registered-study-family)

The Provenance Run Crate 0.6 profile tracks workflow plans and step
executions as distinct records. TextForensics follows that distinction
in its native study workflow. The plan check records whether the archived
plans agree with the registration. Family replay records the outcome of
reproducing the assessments.
[Provenance Run Crate 0.6](https://www.researchobject.org/workflow-run-crate/profiles/provenance_run_crate/index.html)

A 2026 study of cross-validation illustrates how dependence between
evaluation units can distort false-positive control in a statistical test.
The paired holdout workflow checks known source links within the
evaluation set before scoring. The study's sampling record supplies the
evidence for treating the remaining pairs as independent test units.
[Zeng et al., preprint v2](https://www.biorxiv.org/content/10.64898/2026.05.17.724301v2) · [Paired operating-point checks](CALIBRATION.md#checking-a-predeclared-operating-point)

MLCommons' Croissant 1.1 uses W3C PROV-O to describe derivation at
dataset, file and individual record level. The distinction matters for
holdouts. A file digest identifies the bytes, while a common document ID
can identify an excerpt or a revision in a different file. The native
verdict benchmark now records both split digests and checks related
documents using the identifiers supplied by the corpus author. Dataset
release, license and independent sampling still belong in the corpus
record. [MLCommons, February 2026](https://mlcommons.org/2026/02/croissant-1-1-standard/) · [Croissant specification](https://docs.mlcommons.org/croissant/)

Scikit-learn's grouped cross-validation guidance treats repeated
observations from a subject as a unit when the evaluation targets unseen
subjects. In a text corpus, excerpts and rewrites can share a source even
when each row has a distinct locator. TextForensics now follows supplied
source identifiers and normalized-text matches across the fit and
evaluation files. Its overlap count measures linked source groups. An
interval for a population still needs a justified sampling unit.
[Scikit-learn grouped evaluation](https://scikit-learn.org/stable/modules/cross_validation.html#cross-validation-iterators-for-grouped-data) · [DetectRL-X authors' matched designs](https://aclanthology.org/2026.acl-long.1773/)

The scikit-learn threshold guide describes how post-training cutoff
selection changes decisions on a fixed score scale and why it requires its
own validation data. TextForensics records the fitted rule and tie policy,
the identity of the fit split, and separate held-out evaluation counts.
[Threshold tuning guide](https://scikit-learn.org/stable/modules/classification_threshold.html)

In their paired study of non-native English academic manuscripts, Park,
Jeong and Kim found detector responses varied with professional editing
of the same material. Preserve the source ID across editorial variants and
record the human population and editing context before qualifying a human
false-positive ceiling. [EMNLP Industry Track, October 2026](https://aclanthology.org/2026.emnlp-industry.109/)

Saha and Feizi tested 12 detectors against 15,000 examples with varying
amounts of AI polishing. Their observed detector responses motivate
preserving the original and edited outcomes for the same source.
TextForensics records the joint verdicts, including abstentions and
failures. In the OpAI-Bench endpoint pilot, the two marginal decision
counts differed by two while 34 of 128 paired sources changed verdict.
[Findings of ACL, July 2025](https://aclanthology.org/2025.findings-acl.1303/) · [Paired measurements](CALIBRATION.md#opai-bench-endpoint-pilot)

The TextForensics follow-up also explored fixed character and word
TF-IDF classifiers. Both ranked edited endpoints well in this corpus,
but their global cutoffs flagged 15 and two of 128 human reports. This
makes report compliance with a 1% human false-positive ceiling a concrete
acceptance check for a subsequent candidate. Independent editorial
cohorts are needed to distinguish transferable signals from corpus cues.
[CPU evaluation and exact counts](CALIBRATION.md#exploratory-lexical-classifiers)

Shan, Lee and Hao found that entropy and lexical diversity separated
directly generated text from human text across their studied settings.
The same stylometric features separated edited human writing much less
effectively. Jung and colleagues designed an evaluation that controls
genre and surface cues. Together these results motivate keeping editing
and direct generation distinct and checking that source and formatting
signals cannot account for the reported separation.
[Shan et al., EMNLP 2026](https://aclanthology.org/2026.emnlp-main.1725/) · [Jung et al., EMNLP 2026](https://aclanthology.org/2026.emnlp-main.2177/)

Voznyuk and Grabovoy found that a PDF line-break artifact helped separate
the source classes in several scientific-document benchmarks. On two
TextForensics cohorts, a separate fixed-width wrapping study found 26
changes in 16,384 native verdict comparisons, all between human-like and
abstention. Test extraction and typography separately when these differ
between the human and generated sources.
[Document Insights 2026](https://aclanthology.org/2026.docinsights-1.13/) · [TextForensics wrapping study](CALIBRATION.md#native-stability-under-fixed-width-wrapping)

Abubakar and colleagues found that generalization in their Hausa news
experiment depended on the generator family. Stowe and Patil compared
detectors across English test sets and creative human writing. These
studies support separate language, generator and genre holdouts. A
matched score or a green replay provides software evidence only.
[Widening NLP Workshop, October 2026](https://aclanthology.org/2026.winlp-main.5/) · [LREC, May 2026](https://aclanthology.org/2026.lrec-1.329/)

Li and colleagues evaluated how people used three detector-and-interface
packages in a controlled study. Their findings motivate keeping each
measurement beside its provenance and stating which decision it describes.
Traub and colleagues distinguish risk among accepted decisions from risk
across the whole sample in selective classification. For an adapter that
can abstain, preserve decision coverage and the denominator of each rate.
A numerical cutoff alone cannot establish the FPR of the adapter's
categorical decision. [Findings of EMNLP, October 2026](https://aclanthology.org/2026.findings-emnlp.1539/) · [NeurIPS 2024](https://proceedings.neurips.cc/paper_files/paper/2024/hash/047c84ec50bd8ea29349b996fc64af4b-Abstract-Conference.html)

1. Freeze the scoring implementation, input representation, decision rule,
   fit split, held-out split, and labels before interpreting a rate. Keep a
   source-group identifier with related texts and editorial variants.
2. Record the human and AI sample counts, positive predictions, abstentions,
   and excluded or failed observations. Report coverage by reference class.
   The current scalar threshold path assigns a decision to every scored row.
3. Use a held-out interval for each stated false-positive ceiling. With zero
   errors and independent human observations, the one-sided 95% exact
   binomial upper limit is `1 - 0.05 ** (1 / n)`. It first falls below 1% at
   `n = 299`. Correlated writing variants share a source group, so repeated
   edits cannot supply independent sample counts. Simultaneous claims
   across multiple slices need a declared uncertainty policy.
   [NIST exact binomial limits](https://itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm)
4. Preserve an undefined rate when its denominator is zero. When the held-out
   evidence is too sparse for the stated ceiling, record the measurement and
   its uncertainty and withhold the supported verdict.
   [Calibration artifacts](CALIBRATION.md#42-evaluation-result)

### Score shift in paired and grouped probe runs

The two-sample KS distance describes the change in score distributions.
Its conventional p-value assumes independent samples from continuous
distributions. Repeated probe items have paired scores, and related
items can share run effects. A paired randomization swaps the two run
labels together for the unit whose labels are exchangeable.
[SciPy two-sample KS](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ks_2samp.html) · [SciPy paired randomization](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html)

The synthetic comparison tested 200 runs per scenario. Each run has
100 paired items across 20 independent source groups. Items share
source-level locations and run offsets. The simulation changes the
mean on the current run by zero or 0.35. It counts a breach when the KS
distance is at least 0.10 and the one-slice p-value is below 0.05. Each
sampled comparison uses 199 label assignments and includes the observed
assignment in the p-value calculation.

| Method | Zero-shift breaches | Shifted breaches |
| --- | ---: | ---: |
| Independent-sample approximation | 21 of 200 | 116 of 200 |
| Swap labels independently within each item | 83 of 200 | 174 of 200 |
| Swap labels together within each source group | 7 of 200 | 73 of 200 |

The source-group swaps preserve the dependence built into this model.
The experiment isolates the KS rule for one slice. Qualification
requires frozen probes, prespecified drift scenarios, and the complete
alert policy, including repeated-run decisions and the family of
comparisons.

```bash
python scripts/reproduce_paired_score_shift.py
```

[Reproduction script](../scripts/reproduce_paired_score_shift.py) · [Paired probe implementation steps](CPU_RELEASE_HANDOFF.md#qualify-score-shift-alerts-for-paired-probes)

The reusable paired KS diagnostic shares its score-event calculation with
the reproduction script. It enumerates the assignments when they fit the
budget and reports a seeded Monte Carlo tail otherwise. A group whose
reference and current score distributions are identical contributes zero
to the statistic for either assignment. The diagnostic tracks these groups
in the cohort size and omits their signs from enumeration. Each retained
assignment then represents the same number of full assignments. For
sampling, the numerator and denominator both include the observed
assignment.
[Paired score example](PYTHON_API.md#compare-paired-scores-with-known-source-groups) · [Randomly drawn permutations](https://doi.org/10.2202/1544-6115.1585)

#### Shared groups across a comparison family

The saved-run simulation compares three prespecified slices, each with
50 items across the same eight source groups. Items share a source
location and one source-level offset per run. Each scenario has 200
replicates with the same underlying draws. In the shifted scenario,
current scores increase by 0.55 in the current-generator slice. The
diagnostic enumerates the group assignments and counts tails below
0.05, with and without the Holm adjustment over all three slices.

| Scenario | Any slice, raw | Any slice, Holm | Current-generator slice, raw | Current-generator slice, Holm |
| --- | ---: | ---: | ---: | ---: |
| Stationary | 1 of 200 | 0 of 200 | 1 of 200 | 0 of 200 |
| Shift in one slice | 22 of 200 | 3 of 200 | 22 of 200 | 3 of 200 |

The shift produced few adjusted rejections in this eight-group design.
With a positive observed KS distance and exhaustive exchanges across
`g` active groups, both the original labeling and the labeling with
every group swapped attain the observed distance. The smallest possible
raw tail is therefore at least `2 / 2**g`. Even the first Holm threshold
of `0.05 / 3` needs at least seven active groups in this family.
Holm's procedure controls family-wise error for valid individual
p-values under arbitrary dependence. Slices can share source groups,
and each slice's paired test still depends on its exchangeability
assumptions.
Record the active group count and the attainable tail resolution when
planning sensitivity experiments. Operational qualification also needs
real probes and the full alert rule.
[Holm adjustment in the R statistical manual](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)

```sh
python scripts/reproduce_paired_score_shift.py --family
```

[Saved-run paired comparison](OBSERVATORY.md#compare-paired-scores-from-saved-runs) · [Study source](../scripts/reproduce_paired_score_shift.py)

#### Varying the number of independent sources

A follow-up keeps 50 items in each slice and distributes them as evenly
as possible across eight, sixteen, or thirty-two groups. Both scenarios
share the score draws within each design. Each comparison has a budget
of 999 assignments. The eight-group design uses exact enumeration.
The larger designs use sampled assignments with seed zero.

| Source groups | Stationary family rejections, Holm | Shifted slice rejections, raw | Shifted slice rejections, Holm |
| ---: | ---: | ---: | ---: |
| 8 | 0 of 200 | 22 of 200 | 3 of 200 |
| 16 | 4 of 200 | 123 of 200 | 75 of 200 |
| 32 | 10 of 200 | 166 of 200 | 143 of 200 |

Increasing the number of independent sources raised the observed
sensitivity to the fixed shift in this model. The contrast also changes
the group-size profile and, after eight groups, the tail computation.
For a qualification study, use the audited group-size profile and
prespecify both a false-alert tolerance and a sensitivity target.

```sh
for groups in 8 16 32; do
  python scripts/reproduce_paired_score_shift.py --family \
    --group-count "$groups" --assignment-budget 999
done
```

A budget check used 128 sampled assignments for eight groups and
3,999 sampled assignments for the larger designs. The shifted slice
cleared the adjusted threshold in 3, 69, and 142 of 200 trials.
Stationary family rejections were 0, 4, and 13 of 200. Retain the
assignment budget and seed with the group counts when reporting
measured frequencies.

#### Source grouping in the frozen v1.0.0 manifest

The December 3 metadata audit found 400 item hashes and 400 distinct
`(source_dataset, source_config, source_split, source_id)` tuples. None
of the 50 transformed probes' original text hashes matches a retained
item. These identifiers support exact linkage where it is available. The
manifest provides no document-group field covering all 400 probes.
[Frozen manifest](probe-corpus/v1.0.0/manifest.json) · [Probe corpus schema in Python](../src/textforensics/probe_corpus.py)

The v1 builder saves row keys and transformed base hashes. The v2
builder uses RAID's `source_id` for the human source document.
OpAI-Bench provides `document_hash_id`, a grouping key derived from the
domain and title. DetectRL-X groups through the canonical hash of the
paired human text. A MAGE row key identifies text, and Beemo's prompt
metadata identifies the prompt. Those rows have unknown document
groups in the v2 build.
[RAID data dictionary](https://huggingface.co/datasets/liamdugan/raid#data-fields) · [OpAI-Bench data card](https://huggingface.co/datasets/OpAI-Bench1/OpAI-Bench) · [DetectRL-X paper](https://aclanthology.org/2026.acl-long.1773/)

The v2 design has been exercised on synthetic inputs. Measure group
coverage on the licensed corpus and review the documented keys before
designing an operational comparison. Qualify exchanges at the level
where run labels are exchangeable under the chosen null.
[Dataset adapters](../src/textforensics/datasets.py) · [Corpus builder](../scripts/build_probe_corpus.py) · [Winkler et al., multi-level block permutation](https://pubmed.ncbi.nlm.nih.gov/26074200/)

Run this check from the checkout root. It reads the committed manifest.

```python
import json
from pathlib import Path

manifest = Path("docs/probe-corpus/v1.0.0/manifest.json")
items = json.loads(manifest.read_bytes())["items"]
fields = ("source_dataset", "source_config", "source_split", "source_id")
row_keys = {tuple(item[field] for field in fields) for item in items}
hashes = {item["content_sha256"] for item in items}
bases = {item["base_content_sha256"] for item in items if item["base_content_sha256"]}
assert (len(items), len(row_keys), len(hashes), len(bases)) == (400, 400, 400, 50)
assert not hashes & bases
```

### Agreement with abstentions

Fleiss' original multi-rater statistic assumes the same number of ratings
per item. TextForensics' agreement helper accepts detector abstentions.
It gives each usable text equal weight in observed agreement and pools
the available verdicts when estimating chance agreement. Pairwise
comparisons report their own complete-pair counts, which can differ
across detector pairs. Comparisons across cohorts should report verdict
availability alongside agreement so that changes in coverage are visible.
Multilevel methods can account for related texts when agreement intervals
are needed and the source groups are known.
[Fleiss, 1971](https://doi.org/10.1037/h0031619) · [Vanbelle, 2019](https://doi.org/10.1177/0962280218794733) · [Agreement API example](PYTHON_API.md#inspect-detector-agreement-on-shared-texts)

### Within-document localization

The NIST handbook gives an upper bound of `(k - 1) / sqrt(k)` for a
z-score using the sample standard deviation from the same observations.
TextForensics uses the population standard deviation. For `k >= 2` and
positive variance this rescales the bound to `sqrt(k - 1)`. The reference
therefore reports its chunk count and bound alongside the feature
distributions. A flag identifies a feature contrast for inspection.
[NIST handbook on outliers](https://www.itl.nist.gov/div898/handbook/eda/section3/eda35h.htm)

Tolstykh and colleagues provide character-level labels for generated
intervals in mixed English and Russian texts. They describe interval
detection and whole-document classification as distinct evaluation
tasks. A future localization evaluation should preserve original
offsets, measure boundary errors and report performance by span length
and language. The pinned detection release declares Apache-2.0. Its
`topic_id` groups related variants and its full-AI labels use `[0, len(text)]`.
Check the underlying source terms for the intended evaluation.
[LLMTrace, EMNLP Findings, October 2026](https://aclanthology.org/2026.findings-emnlp.1951/) · [Pinned detection dataset card](https://huggingface.co/datasets/iitolstykh/LLMTrace_detection/blob/332053804f8798177ff2ecb1148e1839ed429ba3/README.md)

Chen and colleagues distinguish the origin of ideas or content from the
origin of their written expression. Their principal four-way result uses
a reconstructed HART split. Performance falls in their source-group-aware
check, and direct four-way transfer to an external dataset is weak. For
TextForensics, preserve separate origin annotations when available from
known source or process provenance. Assess expression localization and
editing direction on independently grouped holdouts, with uncertainty for
unqualified combinations.
[Chen et al., Findings of EMNLP, October 2026](https://aclanthology.org/2026.findings-emnlp.1065/) · [Paper, results and limitations](https://aclanthology.org/2026.findings-emnlp.1065.pdf#page=8)

A local audit verified the two downloaded split hashes against the
release manifest. The validation split has 11,443 rows from 4,596
topics. The test split has 13,588 rows from 5,841 topics. The splits
shared zero topic IDs and zero texts after NFKC, whitespace consolidation
and case folding. An exact `[start, end)` bounds check found 17 invalid
mixed rows in validation and 18 in test. Each split contained 15 Russian
rows with an end past the text, alongside two reversed English spans in
validation and three in test. Every human row had an empty interval list
and every fully AI row spanned the original text.
Among the test rows with valid bounds, human texts cover 2,604 English
and 2,315 Russian topics. Mixed texts cover 2,643 English and 1,807 Russian
topics. Human and mixed topic counts can overlap within a split.
[Pinned split manifest](https://huggingface.co/datasets/iitolstykh/LLMTrace_detection/tree/332053804f8798177ff2ecb1148e1839ed429ba3)

RFC 3339 permits chronological string sorting only under conditions
that include a common zone spelling and fractional precision. A UTC
probe timestamp ending in `00Z` sorts after `00.750Z` lexically even
though the latter event occurred 750 milliseconds later. Stability
assessment now orders UTC instants and checks that every clean run has
a distinct identifier. Runs tied with an alert cannot establish how
many clean observations followed it.
[IETF RFC 3339, section 5.1](https://www.rfc-editor.org/rfc/rfc3339.html#section-5.1)

Python's JSON decoder returns separate types for strings, arrays, objects and
null. JSON Schema validates array items after checking the container type.
The runtime evidence reader now preserves those distinctions. A string such
as `"*en"` previously split into three entries, one of which matched every
declared language. An actual `["en"]` covers English and an explicit `["*"]`
retains its documented wildcard behavior.
[Python 3.15 JSON decoder](https://docs.python.org/3.15/library/json.html#json.JSONDecoder) · [JSON Schema array validation](https://json-schema.org/understanding-json-schema/reference/array)

For zero observed flags in independent human samples, the two-sided 95%
Wilson upper bound simplifies to `z² / (n + z²)`. At 72 samples it is
about 5.065%, at 73 about 4.999%, and at 100 about 3.699%. The repository
uses a policy floor of 100 human and 100 AI samples per qualifying slice.
A reader assessing dependent documents must also account for their common
source when interpreting uncertainty.
[NIST handbook on Wilson intervals](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm)

The W3C Web Annotation model defines text positions in Unicode code
points. Unicode's sentence-boundary specification separately defines
how to select boundaries and tailor them for a language. TextForensics
uses code point positions in the chosen source representation. Its v1
sentence rule remains the package's existing punctuation and following
character heuristic. Broader language coverage requires a versioned
splitter and boundary evaluation on the intended scripts.
[W3C text positions](https://www.w3.org/TR/annotation-model/#text-position-selector) · [Unicode 18.0 text segmentation, September 2026](https://www.unicode.org/reports/tr29/tr29-49.html#Sentence_Boundaries)

For a reproducible comparison, decode each data line in Unicode 18.0's
`SentenceBreakTest.txt` as code points, taking a boundary at each
`÷`. Trim Python whitespace from each reference segment, drop empty
segments and compare the resulting ordered half-open ranges to
`split_sentences_with_offsets`. The current v1 rule matched every range
on 469 of 512 vectors, including 16 whitespace-only or otherwise empty
reference selections. It returned 498 nonempty ranges across the file,
of which 455 matched a reference range exactly. The reference had 545.
For example, the reference splits `.A` at index 1. The v1 splitter
requires intervening whitespace. Python 3.11–3.15 gave identical counts.
These synthetic inputs measure boundary behavior. Estimating localization
accuracy requires labeled passages in the intended language and domain.
The source file's SHA-256 is
`84ca7516e7bd1203ab7e8d888ae77f0a0af0a254d10e09a2847000588848885c`.
[Unicode 18.0 test vectors](https://www.unicode.org/Public/18.0.0/ucd/auxiliary/SentenceBreakTest.txt)

Kim and colleagues measured lexical diversity by word class in
second-language writing using a moving-average type-token ratio. Their
evaluation treats text length and word class as measurement choices.
The TextForensics consistency checker uses a simple type-token ratio
within sentence-based segments. It records the actual target segment
size, describes the lexical quantities it observed and leaves the
unmeasured part-of-speech distribution empty. A declared regional
English tag selects the English text checks. A population-specific
false-positive claim still requires its own observations.
[TESOL Quarterly, May 2026](https://doi.org/10.1002/tesq.70154) · [W3C language tag guidance](https://www.w3.org/International/articles/language-tags/index.en)

#### Mixed-origin report diagnostic

The reproduction feeds the original English test documents to the
mixed-origin report and intersects its AI-consistent ranges with the
annotated character intervals. The report uses its shipped sentence
partition, minimum of 20 words for a segment decision and score cutoffs
of 0.68 and 0.32. The study excludes the whole row when an annotation
range is invalid. The aggregate records counts by language, reference
class and genre, including distinct source topics and insufficient
segment decisions.

| English reference class | Documents scored | Documents with an AI-consistent range | Annotated AI code points overlapped / annotated |
|---|---:|---:|---:|
| Human | 2,604 | 0 | Undefined without annotated AI code points |
| Mixed | 2,662 | 0 | 0 / 1,227,474 |
| AI | 1,746 | 1 | 1,407 / 2,076,301 |

The report gave a directional indication to 49.5% of the code points
in the English mixed documents. Every such indication was human-consistent.

On the English mixed validation rows, 546,490 of 924,824 annotated AI
code points fell in sentences shorter than 20 words. The remaining
code points fell in longer human-consistent sentences (291,941),
longer insufficient sentences (81,460), or whitespace outside the report's
sentence ranges (4,933).

Grouping one, two or four consecutive sentences increased character-level
decision coverage on mixed English validation documents from 50.3% to
57.0% and 65.9%. At most 349 of 924,824 annotated AI code points overlapped
a flag. The [window diagnostic](#window-geometry-and-score-limitations)
measures how many intervals each candidate set could match and how many
matched the observed flags.

GigaCheck evaluates native character intervals using intersection over
union at several thresholds. Its RoFT evaluation also projects those
ranges onto sentences for that benchmark's scoring. The paper describes
separate processing of long document chunks as a limitation because it
can lose dependencies across their boundaries. For a qualified TextForensics
study, freeze both the context window and the unit that the evaluator
matches. Report exact offset overlap alongside any sentence-level score.
[GigaCheck, ACL Findings 2026](https://aclanthology.org/2026.findings-acl.213/)

The same input splits compare the current `A–Z` and `0–9` lookahead
with a candidate that also accepts Unicode uppercase letters and decimal
digits. Both accept the same opening punctuation. The comparison asks
whether each annotated start or end falls on a sentence start or end
respectively.

| Mixed reference class | Intervals | Starts, current / candidate | Ends, current / candidate |
|---|---:|---:|---:|
| Russian validation | 5,319 | 787 / 4,892 | 687 / 4,602 |
| Russian test | 6,246 | 913 / 5,681 | 816 / 5,425 |
| English test | 6,037 | 5,608 / 5,608 | 5,541 / 5,541 |

Both rules matched every range on 469 of 512 Unicode 18.0 sentence
test vectors after whitespace trimming. The LLMTrace alignment checks
only the annotated origin boundaries. Russian detector performance
remains unmeasured, and such measurements require a separately scoped
method and operating point.
[Aggregate diagnostic](validation/llmtrace-span-diagnostic.json) · [Measured revision](https://github.com/strmt7/TextForensics/commit/a40259e3acdc5bcb7debc73263939a1d2a25cde7)

An exploratory comparison on the same validation rows used the `en` and
`ru` locale sentence iterators from Node 24.22.3 with ICU 78.3, and
`uniseg` 0.10.1 in Python. The ICU output was converted from UTF-16 to
code point ranges before applying the same whitespace trimming in both
implementations. Each matched all 512 Unicode 18.0 test vectors in this
check.

| Validation language | Intervals | ICU aligned starts / ends | uniseg aligned starts / ends |
|---|---:|---:|---:|
| English | 4,725 | 4,543 / 4,422 | 4,545 / 4,455 |
| Russian | 5,319 | 4,956 / 4,691 | 4,956 / 4,695 |

The pure-Python validation pass took about 140 seconds on the local CPU,
including input verification and counting. Measure latency independently
on representative documents before choosing how to expose a versioned
partition in the product.
[ICU boundary analysis](https://unicode-org.github.io/icu/userguide/boundaryanalysis/) · [uniseg sentence boundary API](https://uniseg-py.readthedocs.io/en/latest/sentencebreak.html)

To reproduce the diagnostic locally, download the pinned `valid.jsonl`
and `test.jsonl` files from the split manifest and run the script from
a checkout with TextForensics installed. Compare the output with the
tracked aggregate. The script verifies both input hashes and checks
topic IDs and normalized text across the splits.

```bash
python scripts/reproduce_llmtrace_spans.py /path/to/valid.jsonl /path/to/test.jsonl > diagnostic.json
cmp diagnostic.json docs/validation/llmtrace-span-diagnostic.json
```

#### Fixed-threshold interval matching

The interval evaluation matches the report's AI-consistent sentence
ranges to annotated ranges at intersection-over-union thresholds of
0.50, 0.75 and 0.90. It compares exact half-open code point ranges using
inclusive thresholds. Each reference range and each predicted range can
take part in one match at a given threshold. The evaluator selects the
earliest eligible pair to maximize the number of matches among ordered,
disjoint ranges. This also fixes the tie rule for boundary error sums.
The public overlap and matching helpers require ordered, disjoint
integer code-point ranges. Rejecting overlapping ranges prevents shared
character counts from exceeding the target geometry. The matching
thresholds use [exact rational arithmetic](https://docs.python.org/3/library/fractions.html)
rather than rounded IoU floats. Software tests on synthetic ranges
check arithmetic and matching cardinality; they do not qualify a
detector's ability to localize authorship.

For eligible English test rows, the document outcome counts a flag when
any range is AI-consistent. It counts a decision without a flag when a
human-consistent range is present and an abstention when every range is
insufficient. Abstentions contribute unmatched reference intervals.
A failed observation leaves its reference intervals unmeasured and makes
the study incomplete. The human summary counts one outcome per original
topic. A known flag takes priority over a failed variant. A failure
leaves an otherwise unflagged topic unresolved.

| Reference class | Eligible documents | Abstained documents | Annotated intervals | Matched intervals at each threshold |
|---|---:|---:|---:|---:|
| Human | 2,604 | 572 | 0 | 0 |
| Mixed | 2,662 | 591 | 6,037 | 0 |
| AI | 1,746 | 337 | 1,746 | 1 |

All 7,012 eligible documents completed. The evaluator excluded three
English mixed rows with invalid offsets and 6,573 Russian rows under the
declared language rule. The one AI match had exact boundaries. Boundary
error means require a matched interval. The 2,604 human topics included
572 abstentions and zero topics with an AI indication. These observations
describe the fixed rule on this cohort. Average precision requires ranked
predictions evaluated across confidence thresholds.
[Aggregate interval evaluation](validation/llmtrace-interval-evaluation.json) · [Measured revision](https://github.com/strmt7/TextForensics/commit/1f88d2754ff82bdd8fc114e6f504552f08ee711d) · [Average precision definition](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.average_precision_score.html)

Use the same pinned `valid.jsonl` and `test.jsonl` files from the boundary
diagnostic to reproduce these counts.

```bash
python scripts/reproduce_llmtrace_interval_metrics.py /path/to/valid.jsonl /path/to/test.jsonl > intervals.json
cmp intervals.json docs/validation/llmtrace-interval-evaluation.json
```

#### Window geometry and score limitations

The diagnostic scores only the English validation split. It groups consecutive
legacy sentences into non-overlapping windows of one, two or four original
sentences. It retains the text between sentences and any final partial group. At
each overlap threshold, it counts maximum one-to-one matches for all windows,
then for windows with at least 20 words, then for observed flags. The first
two counts use the annotations to calculate upper bounds for those candidate
sets. The flag counts come from the existing segment rule applied to each
window. Omitted counts represent zero events. A scoring error stops the
reproduction before it writes a result.

| Sentences per window | Possible matches at IoU 0.50 / 0.75 / 0.90 | Possible after minimum length | Observed matches |
|---|---:|---:|---:|
| 1 | 3,391 / 2,343 / 2,277 | 791 / 442 / 412 | 0 / 0 / 0 |
| 2 | 2,170 / 689 / 540 | 1,749 / 523 / 420 | 1 / 0 / 0 |
| 4 | 1,180 / 310 / 121 | 1,110 / 280 / 102 | 2 / 0 / 0 |

The table covers 4,725 annotated intervals in 2,126 mixed documents.
Two-sentence windows made more length-eligible matches possible at 0.50 IoU,
while both larger widths reduced the number of geometrically possible matches
at 0.75 and 0.90. The gap between possible and observed matches persisted
after the length rule. All widths produced zero flags on 2,056 human topics
and 1,352 fully AI documents. Human-topic abstentions were 404, 418, and 422,
respectively. The script excluded two English rows with invalid annotations
and 5,907 Russian rows. The counts inform development of an alternative rule.
[Aggregate development diagnostic](validation/llmtrace-window-diagnostic.json) · [Measured revision](https://github.com/strmt7/TextForensics/commit/d6c186e1956089ded6f729010dc49d393085a660)

An alternative can score a target sentence with neighboring context and retain
the target sentence's offsets. SenDetEX provides a published example of
combining style and context for sentence-level classification. The LLMTrace
character annotations still require an explicit projection or interval
selection rule when a target sentence spans more than one origin.
[SenDetEX, EMNLP 2025](https://aclanthology.org/2025.emnlp-main.268/) · [LLMTrace, EMNLP Findings 2026](https://aclanthology.org/2026.findings-emnlp.1951/)

```bash
python scripts/reproduce_llmtrace_window_diagnostic.py /path/to/valid.jsonl /path/to/test.jsonl > windows.json
cmp windows.json docs/validation/llmtrace-window-diagnostic.json
```

#### Scoring context with fixed targets

This comparison keeps the legacy sentence ranges, the target's 20-word
minimum, and the detector's score cutoffs fixed. For each eligible target,
it passes the target alone, the target plus one sentence on each available
side, or the target plus two on each available side to the same scorer.
It uses the original text between the selected offsets. Only the target's
range can be flagged. The evaluator pairs the same 20,878 eligible validation
targets across settings, including their abstentions. It reads the test file
for the split overlap check.

| Neighboring sentences per side | Mixed matches at each IoU threshold | Human topics flagged / abstained | Eligible targets changing human-like to abstain | Eligible targets changing abstain to human-like |
|---|---:|---:|---:|---:|
| 0 | 0 | 0 / 404 | 0 | 0 |
| 1 | 1 | 1 / 460 | 2,622 | 1,298 |
| 2 | 1 | 1 / 475 | 2,831 | 1,638 |

The paired comparisons use the same English validation rows as the
window diagnostic. The denominators include 4,725 annotated mixed intervals
and 2,056 human topics. Each nonzero radius found one mixed interval at
all three thresholds while increasing human-topic flags and abstentions.
The one-sentence context also flagged a range in a fully AI document.
That range was below 0.50 IoU with the full-document annotation. The
comparison measures how the existing score responds to surrounding text
at its fixed operating point. It gives no basis to promote either context.
[Aggregate fixed-target diagnostic](validation/llmtrace-fixed-target-context.json) · [Measured revision](https://github.com/strmt7/TextForensics/commit/e1a48efd6a829f277ccafbd53bdd282e04ec4099)

Recent sentence-level work explicitly tests additional context separately
from an author's history of labeled documents. In PHAS-ID, the authors
used that distinction to attribute measured gains to personalization on
their benchmark. A TextForensics context assessment needs the same care
about what additional evidence the method sees and what is available to
the reviewer at inference time.
[Adi et al., EMNLP 2026](https://aclanthology.org/2026.emnlp-main.1282/)

```bash
python scripts/reproduce_llmtrace_window_diagnostic.py --fixed-targets /path/to/valid.jsonl /path/to/test.jsonl > context.json
cmp context.json docs/validation/llmtrace-fixed-target-context.json
```

#### Score ranking within mixed documents

This diagnostic uses the same fixed targets and compares native scores
before applying any verdict threshold. It labels a target as AI-covered
when its entire range falls within the union of annotations and as
human-only when the range has zero annotated overlap. The corpus supplied
1,886 AI-covered targets and 4,616 human-only targets. The projection
excluded 481 partially covered targets and 13,017 below the 20-word
minimum in the 2,126 mixed English validation documents.

Pooled AUROC compares all eligible positive and negative targets. The
within-document measure first compares the two classes within each of 679
documents containing both. It gives half credit to tied scores, averages
document values within each of 671 source topics, and weights the topics
equally. Paired 95% percentile intervals resample those topics with
replacement 2,000 times using seed `20261203`. Each resample preserves
the comparison with the same topics under the target-only setting.

| Neighboring sentences per side | Pooled AUROC | Source mean within-document AUROC | Paired change and 95% interval |
|---|---:|---:|---:|
| 0 | 0.6455 | 0.6821 | — |
| 1 | 0.6283 | 0.5840 | −0.0981 [−0.1278, −0.0684] |
| 2 | 0.6241 | 0.5578 | −0.1243 [−0.1553, −0.0922] |

Both context settings ranked targets less accurately within documents in
all nine measured genres. Genre counts range from 13 to 115 comparable
topics. These development results apply to the projection and score in
this comparison. A held-out localization assessment still requires native
interval recall, source-level human false flags and decision coverage at
a frozen operating point.
[Aggregate ranking diagnostic](validation/llmtrace-target-ranking.json) · [Measured revision](https://github.com/strmt7/TextForensics/commit/e4d2cc2fe12ad9f041284f6bcc65f0e114d5acca) · [Cluster bootstrap for correlated ROC data](https://pmc.ncbi.nlm.nih.gov/articles/PMC10728486/)

```bash
python scripts/reproduce_llmtrace_target_ranking.py /path/to/valid.jsonl /path/to/test.jsonl > ranking.json
cmp ranking.json docs/validation/llmtrace-target-ranking.json
```

### Reproducible installed artifacts

The Python packaging specification defines the source archive's root by
its distribution name and version. The build comparison reads that root's
provenance and the wheel's installed build record independently. The
Reproducible Builds project documents how the caller's umask can change
archive member permissions. The build subprocesses use POSIX umask 0022
alongside the pinned tools, source epoch and hash seed.
[Python Packaging Authority](https://packaging.python.org/en/latest/specifications/source-distribution-format/) · [Reproducible Builds](https://reproducible-builds.org/docs/archives/)

W3C PROV's generation-before-use constraint makes the order of evidence
events explicit. TextForensics applies this to historical assessments
using the precision a record actually carries. Timestamped evaluations
can be compared to an instant. A validation run recorded by calendar date
supports comparison at UTC day resolution.
[W3C PROV Constraints, constraint 37](https://www.w3.org/TR/prov-constraints/#generation-precedes-usage)

### Integration design

- The MCP July 2026 tools specification defines structured result schemas and
  recommends providing serialized JSON text for client compatibility.
  Keep the existing compact text contract in compatibility tests. Measure
  result size and exercise installed clients before introducing structured
  results. [MCP tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)
- Build wheels and source archives through the pinned build backend and
  verify the installed artifact outside the checkout. Preserve the normalized
  build timestamp and compare artifact bytes from independent checkouts.
  PyPA documents `pylock.toml` for repeatable installation. Evaluate parity
  against the current lock before considering a format migration.
  [PyPA build tools](https://packaging.python.org/en/latest/guides/tool-recommendations/) · [PyPA lock specification](https://packaging.python.org/en/latest/specifications/pylock-toml/) · [SOURCE_DATE_EPOCH](https://reproducible-builds.org/specs/source-date-epoch/)
- Enterprise evaluation needs a lifecycle record and documented measurement
  limits. Keep local telemetry settings explicit. If testing opt-in operational
  metrics, use counts, latency, failures, and interface versions, and keep
  submitted text outside the metric dimensions.
  [NIST AI 600-1](https://doi.org/10.6028/NIST.AI.600-1) · [OpenTelemetry semantic conventions](https://opentelemetry.io/docs/specs/semconv/how-to-write-conventions/)

## Benchmarks

### Dataset licence check on December 3, 2026

The public metadata and README at each revision below were inspected
for release-wide dataset terms. The GitHub repository licence fields
are null, and the MixSet card has no licence field or licence tag.
M4 and M4GT-Bench also describe terms for individual source datasets
in their papers. The loader status for these four releases is
`licence_unresolved` pending terms for the exact corpus.

| Dataset | Public record reviewed |
| --- | --- |
| MixSet | [Pinned dataset card](https://huggingface.co/datasets/ONE-Lab/MixSet/blob/b6063c77f660c2ef2e17461d85c24219a88f7d19/README.md) |
| DetectRL | [Pinned repository README](https://github.com/NLP2CT/DetectRL/blob/3472f0ae3cc81133c821e901f6d5c8f79c60dd23/README.md) |
| M4 | [Pinned repository README](https://github.com/mbzuai-nlp/M4/blob/628bf0fcb2e8c6b7ffa71fd1af6be413aced8f7d/README.md) · [EACL paper](https://aclanthology.org/2024.eacl-long.83/) |
| M4GT-Bench | [Pinned repository README](https://github.com/mbzuai-nlp/M4GT-Bench/blob/e33e38b2871f38331056ea7acd35cc1e4c0f97f5/README.md) · [ACL paper](https://aclanthology.org/2024.acl-long.218/) |

### RAID
https://github.com/liamdugan/raid

Large benchmark spanning many generators, domains, decoding settings and robustness transformations. Use it as one major stress-test family, not the only evaluation source.
[ACL 2024 paper](https://aclanthology.org/2024.acl-long.674/)

### MAGE

Li et al. assemble human writing from ten source datasets and machine
text from 27 models. The frozen OpAI-Bench lexical baselines reached
at most 12.63% and 3.39% observed recall in any MAGE domain. This
transfer result leaves open which signals account for the original
OpAI-Bench scores, because the study changes both corpus and generation
regime. The prospective evaluation keeps those two axes explicit and
reports how many human flags buy a given recall in each intended domain.
[MAGE paper](https://aclanthology.org/2024.acl-long.3/) · [TextForensics transfer evidence](CALIBRATION.md#transfer-to-a-separate-corpus)

### DetectRL
https://github.com/NLP2CT/DetectRL

Designed around realistic conditions such as prompt variation, human revision, writing errors, varying length and robustness scenarios.
[NeurIPS 2024 paper](https://proceedings.neurips.cc/paper_files/paper/2024/hash/b61bdf7e9f64c04ec75a26e781e2ad51-Abstract-Datasets_and_Benchmarks_Track.html)

### DetectRL-X

Wu et al. evaluate eight languages across six domains and distinguish
direct generation from polishing, expansion and condensation. The
authors' open dataset card says the strategy files reuse training pairs
and align held-out samples across strategies. Preserve source grouping
across files when comparing strategies and report paired outcomes. Adding
another strategy does not increase the count of independent source texts.
Keep the original split, language and editing operation in the run manifest.
[ACL 2026 paper](https://aclanthology.org/2026.acl-long.1773/) · [Authors' dataset card](https://huggingface.co/datasets/WUJUNCHAO/DetectRL-X)

### M4
https://github.com/mbzuai-nlp/M4

Multi-generator, multi-domain and multilingual benchmark. Its published work emphasizes difficulty generalizing to unseen domains and generators.
[EACL 2024 paper](https://aclanthology.org/2024.eacl-long.83/) · [M4GT-Bench](https://aclanthology.org/2024.acl-long.218/)

## Detector-method references

Potential families to study/integrate only after license/implementation review:
- Binoculars: https://arxiv.org/abs/2401.12070
- Fast-DetectGPT: https://arxiv.org/abs/2310.05130
- DetectGPT: https://arxiv.org/abs/2301.11305
- RADAR: https://github.com/IBM/RADAR

Do not assume a paper's headline result transfers to a new model family, domain or modern generator.

## Fairness / false-positive references

Liang et al. reported frequent false flags on the non-native English
essays in their study of seven detectors. Their comparisons concern
the particular essays, detectors, and study conditions.
[Patterns, 2023](https://doi.org/10.1016/j.patter.2023.100779)

Stowe et al. evaluated 16 detector systems or variants on student
essays. English-language learner essays were more likely to be flagged
by most tested systems, and the authors also observed disparities in
some intersecting subgroups. The direction and size of other effects
varied across detectors. Record locally relevant human populations in
the study plan where the data permits it. Prespecify feasible subgroup
and intersection checks, report the denominator and decision coverage
for each, and keep insufficiently sampled slices visible.
[ACL, July 2026](https://aclanthology.org/2026.acl-long.109/)

## Product-landscape anchor

AITextJury already demonstrates that a local multi-detector workbench with stylometry, likelihood methods, classifiers, calibration and plugins exists:
https://github.com/YiCQi/AITextJury

Therefore TextForensics' defensible identity should remain **detector reliability auditing, applicability, drift, reproducible case files and provenance**, not "we run many detectors".

## Research questions

1. Which detector families provide genuinely independent error information?
2. How quickly does performance degrade outside validated language/domain/length regimes?
3. What minimum text length is defensible per detector family?
4. Can a qualitative Trust Map predict elevated false-positive risk better than a generic confidence indicator?
5. Which benign formatting changes reveal instrumental instability?
6. How often do detector/provider outputs drift on a stable probe corpus?
7. Can calibrated fusion improve TPR at very low human FPR without hiding unsupported regimes?
8. How should mixed human/machine or heavily revised text be represented without forcing a false binary ground truth?
9. How should detector disagreement be communicated so users do not interpret consensus as proof?
10. Which process-provenance evidence meaningfully complements text-only signals?

## Evidence policy

When adding research:
- link the primary paper/repository,
- record publication/version date,
- distinguish published results from TextForensics results,
- document licensing before importing data/code,
- prefer reproducible primary sources over marketing comparisons.
