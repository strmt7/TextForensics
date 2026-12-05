# Detection-power research (R13)

On 2026-12-05 the owner authorized the CPU-only detection-power research
phase. This is a separate scientific program, not a change to the
qualified detector registry or a release. The built-in heuristic remains
unchanged. The evidence report card's worst-slice human false-positive
rate remains unknown.

## Motivation and predeclared design

The prior [lexical classifiers](CALIBRATION.md#exploratory-lexical-classifiers)
ranked OpAI-Bench endpoints well but [transferred poorly to MAGE](CALIBRATION.md#transfer-to-a-separate-corpus).
A 2026 EMNLP study reports promising out-of-domain discrimination with
linear probes on frozen language-model representations; a 2025 ACL
study evaluates conformal false-positive control. These motivate the
experiments below, not an assumption of equivalent results for this
encoder or a guarantee under distribution shift.
[Linear-probe study](https://aclanthology.org/2026.emnlp-main.1352/) ·
[Conformal study](https://aclanthology.org/2025.acl-long.601/)

The [machine-readable protocol](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/protocol.json)
is fixed before scoring. Its first comparison includes:

- Word and character TF-IDF logistic regression, standardized learned
  stylometry, and a small frozen contextual encoder with a linear probe.
- A standardized logistic fusion model and three predeclared feature
  ablations. Fit component detectors on the fit partition, and train
  fusion only on a separately allocated development partition.
- Independent human and AI calibration score bounds. A strict high score
  can flag AI-like; a strict low score can flag human-like. Conflicting or
  unsupported decisions abstain. Compare global, domain, and domain/length
  rules. The one-sided rank rule is
  ceil((n+1)*(1-alpha)); no finite bound exists when that rank exceeds
  the calibration cohort. An exchangeability assumption is necessary.
- An exploratory nearest fitted-class-centroid distance gate, calibrated
  without evaluation data. This is an applicability diagnostic, not
  independent proof of distribution membership.
- A separate leave-one-domain-out comparison, with every component,
  fusion weight and cutoff frozen without the target domain. The
  evaluation also includes an unseen-generator cohort and the unchanged
  built-in native heuristic on the same attempted endpoints.
- Raw margin ordering across versions 0, 4, and 8 of each evaluation
  source. Intermediate observations never enter binary endpoint metrics
  and are not treated as sentence-level localization evidence.

Initial research criteria are a 1% human-FPR ceiling, 80% AI recall,
and 80% human and AI decision coverage. Confidence calculations are
per candidate/rule and familywise across four criteria per domain.
With only 300 human endpoints per domain, the 1% ceiling cannot be
established for all domains even if no false positives are observed.
This is a deliberately **exploratory** experiment, not a qualification.
Do not select a candidate or retune cutoffs against this allocation.

## Frozen inputs and partitions

Use only the existing approved OpAI-Bench research cache at its pinned
revision. The [shard identity](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/opai-shards.json)
contains the exact 28 published SHA-256 digests. No new corpus is
downloaded. The preparation script reconstructs and verifies the known
archived pilot and subsequent 512-source extension; it excludes all
755 distinct reserved source groups before allocating new groups.

| Partition | Source groups per domain | Total source groups | Binary endpoint rows |
|---|---:|---:|---:|
| Fit | 150 | 600 | 1,200 |
| Fusion development | 100 | 400 | 800 |
| Calibration | 200 | 800 | 1,600 |
| Evaluation | 300 | 1,200 | 2,400 |

The evaluation also has one intermediate version per source. The
[aggregate cohort manifest](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/cohorts.json)
records all input and source-roster digests and six pairwise verified
disjointness checks. It includes every remaining available unseen-generator
source before filling the domain quota. That slice is thin and is reported,
not qualified. There is no claim that the known exclusion list covers
every historical use of any source, that separate source groups are
independent random draws, or that this is an external-corpus study.

The encoder is sentence-transformers/all-MiniLM-L6-v2, Apache-2.0,
revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41. The
[encoder identity](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/encoder.json)
pins the official quantized ONNX file and tokenizer bytes.
[Model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41)

Tokenization is local. Up to three evenly spaced 190-content-token
windows are used per document; content-token activations are pooled
and normalized, with exact token-coverage counts. A synthetic smoke
found that the dynamic quantized model's vectors could depend on
other documents in the inference batch (maximum component difference
0.02613 on one fixture). Batches now contain only windows of the
same document; reordered synthetic documents reproduced identical
vectors. That constraint was frozen before scoring. Run with one
CPU thread and the CPU execution provider.

## Reproduce the study

The optional research environment is separate from the dependency-light
core and has no effect on the runtime detector registry. The measured
setup uses Python 3.12 with the following matching versions:

    python -m pip install numpy==2.3.5 scipy==1.17.0 scikit-learn==1.8.0 \
      onnxruntime==1.32.0 tokenizers==0.23.3 pyarrow==24.0.0

Obtain the pinned official files **onnx/model_quint8_avx2.onnx** and
**tokenizer.json** from the model revision above and place them, by base
name, in an external local encoder directory. The scripts verify
all model and shard digests. The shard directory must already contain
the approved dev and test Parquet files; preparation never downloads
corpus text.

    export PYTHONPATH="$PWD/src:$PWD/scripts"
    export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
    python scripts/prepare_detection_power.py \
      --shards /approved/opai-shards --work /outside/repo/r13-cohorts
    python scripts/research_detection_power.py run \
      --work /outside/repo/r13-cohorts --encoder /outside/repo/encoder \
      --output /outside/repo/result.json

Preparation refuses a work directory inside the checkout. Evaluation
reads model scores only after the fit, fusion, calibration, and
unseen-domain folds have been frozen to a local numeric artifact.
Raw corpus rows, vocabulary, encoder weights, fitted probe parameters,
and representation caches remain outside Git. Only aggregate
measurements and identity fingerprints belong in the repository.

The research probe has a local replay entry point:

    python scripts/research_detection_power.py score \
      --artifact /outside/repo/r13-cohorts/frozen-probe.json \
      --encoder /outside/repo/encoder --text-file /outside/repo/document.txt

It emits a raw decision margin and always returns a production
abstain verdict because this candidate is not independently qualified.

## Executed document-level results

The first CPU experiment completed all 7,200 attempted documents on
the frozen allocation. Its
[complete aggregate result](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/document-result.json)
contains every candidate, rule, ablation, unseen-domain fold, and
slice. The original model source is 04bb307. Serialization of the
OOD withholding count initially failed on a NumPy integer after
scoring; the reporting-only repair at 0a42130 replayed all cached
representations and required exact equality of every original fitted
weight, cutoff, centroid, and out-of-domain fold. All candidate results
serialized before the failure matched the replay exactly. There was
no threshold or model change. A separate check also verified zero
sample/group overlaps between each of the four current allocations
and the known prior cohorts.

Each row below uses the predeclared **domain-conditioned** rule
except the unchanged native heuristic. Counts are pooled over
1,200 human and 1,200 AI edited endpoints; pooled rates do not
qualify a worst-slice operating point.

| Candidate | AUROC | Human false flags | AI flags | Human / AI decision coverage |
|---|---:|---:|---:|---:|
| Built-in native | 0.422 | 0 / 1,200 | 0 / 1,200 | 50.2% / 60.5% |
| Word TF-IDF | 0.961 | 18 / 1,200 | 990 / 1,200 | 89.8% / 91.2% |
| Character TF-IDF | 0.964 | 21 / 1,200 | 1,024 / 1,200 | 89.2% / 93.8% |
| Learned stylometry | 0.895 | 12 / 1,200 | 396 / 1,200 | 64.3% / 42.4% |
| Frozen representation | 0.805 | 15 / 1,200 | 327 / 1,200 | 44.9% / 35.6% |
| Full learned fusion | 0.968 | 11 / 1,200 | 989 / 1,200 | 89.4% / 90.0% |

The fusion's observed pooled false-positive rate is 0.92% and recall
82.42%; this is a substantial measured improvement over the unchanged
heuristic on **these** held-out editorial endpoints, not a claim of
general detection accuracy. The four domains reveal the limitation:

| Domain | Human false flags (of 300) | AI flags (of 300) |
|---|---:|---:|
| Abstracts | 1 | 250 |
| Essays | 1 | 272 |
| News | 5 | 232 |
| Reports | 4 | 235 |

News and reports exceed the 1% observed human-FPR ceiling and miss
the 80% recall floor. No domain can establish the required 1% upper
confidence bound with 300 humans at the predeclared familywise error
allocation. The unseen-generator slice under the global fusion rule
has 2/76 human false flags and 52/76 AI flags. The leave-one-domain-out
fusion flags 59/300 human abstracts and 259/300 human reports; it
cannot safely be transferred to unqualified domains.

The representation alone is weaker than lexical models in this
corpus. Dropping representation from the fusion yields AUROC 0.966
versus 0.968 for full fusion; this does not establish an independent
representation advantage. Adding the centroid OOD gate to the domain
fusion retains 11 human flags but reduces AI flags from 989 to 953.
It is not a sufficient distribution-shift safeguard. The domain/length
fusion rule reduces human flags to five by reducing AI flags to 727
and decision coverage to 63.7% human / 65.7% AI. Abstention, recall,
and false-positive trade-offs remain visible.

Raw full-fusion margins increase strictly from v0 to v4 to v8 on
1,159/1,200 trajectories, compared with 883/1,200 for the representation
probe. This is score ordering, not a calibrated fraction or sentence
attribution. The CPU encoder processed 18,669 windows in 717.9 seconds
of measured encoding wall time and sampled 83.57% of the combined
content tokens. The replay CLI returned a raw score and abstention
on a synthetic local document. No production registry or calibrated
probability changed.

## External-corpus exploratory transfer

Before the first new detection-power results were examined, a second
[transfer protocol](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/transfer-protocol.json)
was frozen on the existing pinned MAGE test cache. It reconstructs all
15,360 previously measured MAGE texts, verifies their archived digests,
and selects 768 distinct human and 768 distinct AI records in each of
ten domains from the remaining eligible texts. The new
[cohort manifest](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/transfer-cohort.json)
records 14 successful disjointness checks against the previous sample
and every OpAI partition. No new dataset is downloaded.

MAGE does not supply original source groups for all variants. Exact
normalized-text disjointness is verified, but group independence is
unknown. These records move from edited OpAI endpoints to direct
generation, changing corpus and regime together. Generator slices
are descriptive, because human observations cannot be paired to
specific generators. No threshold or model may be fitted on MAGE.

To reproduce the transfer after the main probe run:

    python scripts/research_detection_transfer.py prepare \
      --mage-csv /approved/MAGE/test.csv --opai-work /outside/repo/r13-cohorts \
      --work /outside/repo/r13-transfer
    python scripts/research_detection_transfer.py run \
      --opai-work /outside/repo/r13-cohorts --work /outside/repo/r13-transfer \
      --encoder /outside/repo/encoder --output /outside/repo/transfer-result.json

The runner verifies exact reconstructed base and fusion weights against
the previously frozen numeric model artifact before opening transfer
records for scoring. It applies the original global decision rules and
the original exploratory OOD distance gate, and compares the unchanged
native heuristic on the same attempted endpoints. The transfer is not
a production qualification.

### Executed transfer results

The [aggregate](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/transfer-result.json)
records all 15,360 attempted endpoints, 7,680 per class. The original
fit and fusion weights were reproduced exactly before scoring. The
original global operating points were applied without adaptation.

| Candidate | AUROC | Human AI-like count | AI AI-like count | Coverage H / AI |
|---|---:|---:|---:|---:|
| Native heuristic | 0.531 | 0 | 47 | 53.6% / 38.3% |
| Word | 0.541 | 70 | 262 | 93.0% / 88.8% |
| Character | 0.493 | 12 | 410 | 97.3% / 95.4% |
| Learned stylometry | 0.574 | 44 | 1,360 | 89.0% / 86.0% |
| Representation | 0.504 | 640 | 795 | 45.6% / 48.0% |
| Full fusion | 0.544 | 32 | 726 | 97.6% / 93.8% |
| Fusion without lexical | 0.564 | 78 | 1,466 | 86.2% / 86.1% |
| Fusion without representation | 0.547 | 15 | 634 | 98.4% / 94.7% |
| Fusion without stylometry | 0.512 | 31 | 437 | 96.6% / 94.2% |
| Full fusion, OOD gated | 0.544 | 16 | 499 | 39.1% / 34.3% |

The frozen full fusion flags 0.417% of the human endpoints and only
9.453% of AI endpoints, versus 82.417% AI recall with the original
domain-specific OpAI rules. On MAGE, 6,480 AI endpoints receive a
human-like verdict; high decision coverage clearly does not establish
reliability. Domain human flags exceed the observed 1% ceiling in
sci_gen (10/768) and squad (14/768). The OOD gate withholds 9,338
observations by distance; it reduces human flags but also recall and
coverage substantially. Its AUROC is unchanged because raw margins are
unchanged. No candidate achieves the research recall and coverage
criteria together with the false-positive criterion. The encoder
processed 24,921 windows in 786.0 seconds of single-threaded CPU
encoding, covering 3,346,065 of 4,120,183 content tokens (81.2%).

These are measured transfer failures, not a general-purpose improvement.
The transfer allocation remains evaluation-only. Do not select new
weights, features, calibration or OOD bounds using these results; future
training needs independent license-approved data and a separate new
external evaluation. The native default and evidence registry remain
unchanged.

## Separate mixed-origin sentence and span experiment

The document-level probe does not imply sentence attribution. A separate
[segment protocol](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/segment-protocol.json)
uses the existing frozen original-source allocation and reads the v4
intermediate trajectory for each group. It selects one eligible human
and one eligible AI sentence per source for fitting, fusion, calibration,
and paired evaluation. Sentence labels come from the upstream annotations,
not document predictions. The minimum is 20 words; any normalized text
shared across sources or conflicting labels is excluded before scoring.

The [segment cohort manifest](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/segment-cohort.json)
records eligibility for every original source:

| Partition | Allocated source groups | Eligible paired sentence groups |
|---|---:|---:|
| Fit | 600 | 519 |
| Fusion | 400 | 348 |
| Calibration | 800 | 681 |
| Evaluation | 1,200 | 1,038 |

All six paired-sentence split disjointness checks passed. The independent
full-localization subset contains 64 original evaluation groups per
domain (256 total) selected without scores. It contains 4,866 annotated
sentences, of which 2,120 meet the length and exact-text eligibility
rules. All other sentences remain attempted abstentions. Exact sequential
sentence-to-text offsets and valid reference geometry are available for
234 documents; the remaining documents still contribute sentence
decisions, with missing span geometry explicitly reported.

The separately trained stylometry and representation models, and their
independently fitted fusion, use fixed global/domain/length decision
rules on the paired sentence cohort. The full localization subset uses
the frozen global rule and measures sentence attempts, the number of
documents with at least one false AI flag on a human sentence, character
precision/recall, and interval matches at the existing exact IoU
thresholds. A per-sentence calibration bound must not be interpreted
as a document-level false-flag guarantee.

    python scripts/research_detection_segments.py prepare \
      --shards /approved/opai-shards --opai-work /outside/repo/r13-cohorts \
      --work /outside/repo/r13-segments
    python scripts/research_detection_segments.py run \
      --work /outside/repo/r13-segments --encoder /outside/repo/encoder \
      --output /outside/repo/segment-result.json

### Executed sentence and span results

The separate CPU study completed all 2,076 selected paired sentence
endpoints and 4,866 full-localization sentence attempts. The
[complete segment artifact](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/segment-result.json)
records all rules, candidate margins and outcomes in aggregate, and
the exact character/interval measurements.

| Candidate (domain rule, except native baseline) | AUROC | Human false flags (of 1,038) | AI flags (of 1,038) |
|---|---:|---:|---:|
| Native segment rule | 0.577 | 0 | 0 |
| Learned stylometry | 0.706 | 1 | 16 |
| Frozen representation | 0.629 | 17 | 52 |
| Segment fusion | 0.726 | 8 | 22 |

Global fusion flags only 17 of the 1,038 selected AI sentences.
On the full localization subset it flags one of 2,377 human
sentences and 18 of 2,489 AI sentences, with one of 256 documents
containing a human false flag. The exact aligned character
precision is 91.62%, but character recall is only 1.07%; that is
not useful fine-grained attribution coverage. There are 22 documents
without exact sentence alignment, 2,741 too-short sentences, and
five shared-text sentences that abstain before model scoring.
The native segment rule flags no AI sentences. None of these
research candidates is qualified for mixed-origin localization.

## CPU precision comparison

The official full-precision ONNX file from the same pinned encoder
revision is separately identified in
[encoder-fp32.json](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/encoder-fp32.json).
The [precision protocol](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/precision-protocol.json)
freezes 16 paired fit sources per domain (128 documents) without
accessing evaluation data. It alternates quantized/full-precision
inference order, uses identical tokenizer windows and pooling, and
requires repeated vectors to reproduce within the fixed CPU context.

Measure model bytes, matched inference wall times, vector cosine
similarity and the numerical difference in the same frozen quantized
head's raw margins. This is a development diagnostic, not a comparison
of independently trained classifiers or evidence of transferable
accuracy.

    python scripts/compare_detection_encoder_precision.py \
      --work /outside/repo/r13-cohorts --quantized /outside/repo/encoder \
      --full-precision /outside/repo/encoder-fp32 \
      --output /outside/repo/precision-result.json

### Executed precision results

The [matched CPU diagnostic](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/precision-result.json)
used 128 development-only documents and exactly 337 windows. The
quantized model has 23,046,789 bytes versus 90,405,214 for FP32
(74.5% smaller). In alternating single-threaded runs, mean matched
encoding time was 13.31 seconds quantized versus 17.06 seconds FP32,
about 22% lower wall time on this machine. Each encoding's repeat
vectors were byte-identical. Cross-precision mean cosine similarity
was 0.99370 (minimum 0.98963); nevertheless, the same frozen head's
mean absolute raw margin delta was 0.564, with maximum 1.703.
Therefore quantization is part of the detector identity, not a
transparent substitution for a qualified operating point.

## Fixed pretrained challenger on fresh original sources

After the first document study exposed weak standalone representation
power and severe domain transfer failures, a second fixed pretrained
classifier was selected prospectively on **new** otherwise-unused
OpAI groups. The model is the official ONNX Community int8 conversion
of George Drayson's ModernBERT detector, Apache-2.0, pinned at
6dcd8a3100e75d1224d7222d883bde596113d3f3. Its published card declares
MAGE and RAID training and identifies the second logit as
machine-generated; the model is not evaluated on MAGE in this experiment.
[Original model](https://huggingface.co/GeorgeDrayson/modernbert-ai-detection-raid-mage) ·
[Pinned ONNX model](https://huggingface.co/onnx-community/modernbert-ai-detection-raid-mage-ONNX/tree/6dcd8a3100e75d1224d7222d883bde596113d3f3)

The [protocol](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/pretrained-protocol.json)
excludes the 755 known prior source groups and all 3,000 original R13
groups. It freezes 280 new calibration and 320 new evaluation source
pairs, with eleven verified exact-text/source disjointness checks.
Neither the pretrained weights nor the previously fitted fusion weights
are changed. A third, language-neutral structural probe is fitted only
on the original fit partition. All three research classifiers use the
same new global calibration cohort, with strict raw-margin bounds. The unchanged native heuristic
is compared on the same 640 evaluation endpoints. The pretrained
classifier uses fixed document-local token windows; its output
is the mean raw AI-minus-human logit margin, not a probability.

The same new protocol also compares the legacy English semantic
consistency diagnostic with an experimental equal-weight aggregate
of its four distinct components. The historical implementation gives
the hapax-variation term two entries; the research alternative gives
each distinct component one. This is an explicit hypothesis, not
a silent production score change. Undefined scores remain abstentions,
and its AUROC is conditional on available scores.

The language-neutral probe replaces the English lexical inventory with
15 normalized Unicode structure statistics: sentence-unit and unit-length
moments, diversity, entropy, repeated bigrams, Unicode category fractions,
spacing, line breaks, and sentence-terminal punctuation. It uses word-like
letter/number sequences with combining marks in whitespace-oriented
scripts, and approximate letter/mark clusters in dominant Han, kana and
Thai scripts. Its sentence spans preserve original offsets. Tests cover
Greek, Arabic, CJK, Thai and German fixtures; these demonstrate extraction,
**not** multilingual detection accuracy. The new measured comparison is
English only. No production feature or language applicability contract changes.

    python scripts/research_detection_pretrained.py prepare \
      --shards /approved/opai-shards --opai-work /outside/repo/r13-cohorts \
      --work /outside/repo/r13-pretrained
    python scripts/research_detection_pretrained.py run \
      --opai-work /outside/repo/r13-cohorts --work /outside/repo/r13-pretrained \
      --encoder /outside/repo/encoder --pretrained /outside/repo/modernbert \
      --output /outside/repo/pretrained-result.json

The corpus and model provenance cannot establish every pretraining
source relationship, and the small evaluation allocation cannot
qualify a worst-slice false-positive ceiling. No evidence registry
or default detector is changed.

### Executed fresh-source comparison

The [aggregate result](https://github.com/strmt7/TextForensics/blob/main/benchmarks/detection-power/pretrained-result.json)
records the fixed candidate identities, exact structural feature inventory,
weight fingerprint and independently frozen calibration cutoffs. On the
320 human and 320 AI endpoints, all three non-native probes use the
same 280 human and 280 AI calibration allocation:

| Candidate | AUROC | Human AI-like count | AI AI-like count | Coverage H / AI |
|---|---:|---:|---:|---:|
| Native heuristic | 0.425 | 0 | 0 | 54.4% / 64.4% |
| Unicode structural probe | 0.928 | 1 | 150 | 73.8% / 56.3% |
| Pretrained ModernBERT int8 | 0.719 | 0 | 4 | 38.8% / 10.3% |
| Previously frozen full fusion | 0.964 | 1 | 216 | 92.8% / 79.4% |

The previously frozen fusion retains strong in-corpus ranking but its
67.5% AI recall and 79.4% AI decision coverage miss the proposed floors.
The inexpensive, language-inventory-free structural candidate flags
46.875% of AI endpoints with one human false flag; its lower coverage,
one false flag among 80 report-domain humans, and English-only evaluation
preclude qualification. The ModernBERT classifier flags only 1.25% of
AI endpoints despite no observed human false flags. Its result is
especially limited in news and reports. No model or rule is promoted.

The ModernBERT int8 model's 1,200 calibration/evaluation documents
require 2,907 windows and 750.83 seconds of single-threaded CPU encoding
(605,308/649,182 content tokens covered). The frozen MiniLM encoding
on the same documents takes 120.92 seconds. The model files are
150,872,643 and 23,046,789 bytes respectively. These are specific
matched-hardware encoding measurements with different model and
window definitions, not total end-to-end latency or GPU benchmarks.

The semantic comparison has defined scores for 298 human and 315 AI
endpoints. Conditional AUROC is 0.560 for the legacy score and 0.551
for the distinct-component aggregate. Their AI-like human/AI counts
are 4/5 and 3/6, respectively, out of 320 attempted endpoints per
class. Both leave essentially all observations undecided; neither
supports changing the production score. Undefined scores remain
abstentions and no missing observations enter the conditional ranking.

These results reinforce the need for independent data and qualified
decision policies. Do not choose a configuration or tune the calibration
using this final comparison allocation.

## Late-2026 research implications for the next design

The December 5 literature check also identifies four directions that
are worth testing *on independent development data*, not tuning the
existing test sets:

- [Chernikov et al., WAC 2026 (PAWN++)](https://aclanthology.org/2026.wac-1.25/)
  reports excellent MAGE discrimination with a compact model of
  likelihood signals from frozen LMs, but much poorer real-web
  rewrite discrimination. At 1% human FPR, no evaluated detector
  captured more than 12% of rewrites by their frontier generator.
  This motivates a small frozen likelihood-feature comparator
  and a separate real-world editorial qualification, not a direct
  transplant of the reported MAGE operating point.
- [El Attar et al., IJCNLP-AACL 2026](https://aclanthology.org/2026.findings-aacl.10/)
  studies 284 linguistic features on 30 LLMs and 10 domains.
  Lexical richness is relatively consistent in their English
  experiments, while many other indicators depend on context.
  Compare length-conditioned richness and inexpensive structural
  features against lexical and neural alternatives rather than
  assuming all stylometric cues are robust or directionally stable.
- [Macko and Kopál, ACL Findings 2026 (CEAID)](https://aclanthology.org/2026.findings-acl.1458/)
  finds that fine-tuned detectors trained on Central European languages
  perform best for the languages studied. A universal Unicode feature
  extractor alone cannot establish multilingual discrimination.
  Obtain language-specific annotated training and evaluation groups,
  measure transfer separately and withhold unsupported language cells.
- [Chen et al., EMNLP Findings 2026 (D2C-Routing)](https://aclanthology.org/2026.findings-emnlp.1065/)
  distinguishes content origin from expression origin in mixed writing.
  Its four-way benchmark outcome cannot be compared directly with
  our binary document or sentence endpoints. Future annotation and
  model design should distinguish composition from wording when
  labels and independent data support that distinction; avoid
  projecting a binary raw margin into a percentage of authorship.

These are the authors' experimental findings, not TextForensics
results. No additional datasets were acquired, and no detector was
promoted on the strength of the literature.

## Prospective qualification denominators

The program needs substantially larger independent human slices before
a 1% ceiling can be established. The planning utility uses the exact
one-sided binomial upper bound and an explicit Bonferroni allocation
for the *future* protocol; it never opens any corpus or existing scores.

    python scripts/plan_detection_power_qualification.py --slices 4
    python scripts/plan_detection_power_qualification.py --slices 12

For one locked candidate, familywise alpha 0.05, and four simultaneous
criteria per slice, the minimum independent attempted human denominator
per slice is:

| Hypothetical human false flags | 4 slices | 12 slices |
|---:|---:|---:|
| 0 | 574 | 684 |
| 1 | 793 | 915 |
| 2 | 982 | 1,114 |
| 3 | 1,156 | 1,297 |

These are exact conditional-on-count minima, not a prospective power
guarantee. Lock sample sizes, slice definitions and permissible errors
before seeing new evaluation results. A design must also have enough AI
and human observations for the independent recall and coverage lower
bounds, and account for source clustering rather than treating multiple
versions of the same source as independent. Calibration is a separate
allocation. These calculations supplement, not amend, the existing
W8 evidence contract.

## Next scientific stages

1. **Data governance and design.** Retain every CPU result, including
   unsuccessful ablations and transfer. Obtain the owner's approval
   for independent, license-compatible multilingual, editorial, native
   generation, and mixed-origin data; verify original source IDs and
   exact normalized-text disjointness across development, calibration,
   and final evaluation. Never use the existing R13 or prior evaluation
   groups for fitting, cutoff selection, or early stopping.
2. **Model comparison on development only.** Test a matched-data
   fine-tuned baseline, frozen language-model representations (not just
   the MiniLM sentence encoder), trained stylometry, lexical features,
   and the fixed external classifier. Train and select the architecture
   on independent development groups. Measure the separate incremental
   contribution of each model family; remove costly redundant features
   only on development evidence. Treat model/tokenizer revision,
   pooling, precision, text windows and device as detector identity.
3. **Calibration and applicability.** Freeze one selected candidate and
   decision policy before the final evaluation. Calibrate high/low
   raw-margin thresholds on separately allocated source groups; withhold
   unsupported cells. Test applicability on a separate shift-development
   allocation. Do not equate a centroid distance or a confident model
   margin with validated in-distribution membership.
4. **Mixed-origin and multilingual research.** Qualify a separate
   sentence/span model against source-grouped human/machine annotations;
   document-level margins are not sentence-level authorship probabilities.
   Measure exact offset alignment, full-document false flags, recall,
   abstention and character/interval overlap. Measure per-language and
   per-script feature behavior and model performance with actual
   licensed multilingual text; do not promote the structural fixture
   tests to multilingual scientific evidence.
5. **Owner GPU and external holdout.** On the owner's GPU, compare
   matched-data models and quantized/full-precision variants, measure
   device memory, throughput and latency, and validate repeatability.
   Freeze identities and one final operating point before a new
   external, source-independent qualification. Report all attempted
   denominators, failed observations, coverage, confidence bounds,
   domain/language/editing/length/generator slices and unknowns. Calculate
   calibration error only for separately validated probabilities.
6. **Integration, not release.** Only after new independent gate results
   support the intended scope, version the adapter and calibration,
   update the applicability and evidence registry, add CLI/API/UI
   parity, and repeat release artifact verification. No automatic
   promotion, release, tag, or GPU qualification occurs in this phase.
