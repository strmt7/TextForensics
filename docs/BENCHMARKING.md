# Benchmarking and calibration standard

Performance claims are part of the scientific surface of TextForensics. Treat them like code.

## Benchmark families

Use multiple public benchmarks because no single dataset represents deployment:

- **RAID** — broad generator, domain, decoding and robustness coverage: https://github.com/liamdugan/raid
- **DetectRL** — realistic prompts, human revision, writing errors and varying lengths: https://github.com/NLP2CT/DetectRL
- **M4** — multi-generator, multi-domain and multilingual generalization: https://github.com/mbzuai-nlp/M4

Additional datasets require clear license, provenance and evaluation purpose.

The Python dataset adapters map upstream records into local samples. A
sample with a known binary label can be exported as a benchmark row,
with observation and source document identifiers preserved. Keep local
sample text and the cache manifest together when reproducing a study.
[Preparing a dataset sample](PYTHON_API.md#prepare-a-dataset-row-for-a-local-benchmark)

The cache uses UTF-8 JSON Lines. Reproduction readers preserve Unicode
separators inside strings and accept LF or CRLF record endings. The
November DetectRL-X reproduction recorded this case in the 16,000-row
training cache and the 8,000-row test cache.
[Archived DetectRL-X reader note](https://github.com/strmt7/TextForensics/blob/a4ab44b9bff8fdcfce755a1d00e9667530c63048/scripts/reproduce_w8b_detectrl_x.py#L528) · [JSON Lines format](https://jsonlines.org/)

The RAID, OpAI-Bench, and GhostWriter measurement scripts and the joint
RAID/MAGE qualification script can resume a raw JSONL checkpoint. Re-run
the original command to reuse saved responses. The reader retains complete
records, restores a missing final newline, and removes an unreadable final
record so its offset can be fetched again. It stops if an unreadable record
precedes another saved record. Published benchmark evidence should refer
to the normalized sample and its manifest.

Native reference labels are typed observations. The MAGE adapter reverses
its documented native integer polarity (1 human, 0 machine) only after
checking that the label is an integer and cross-checking recognized
source-field markers.
GhostWriter preserves its integer ternary label semantics, leaving fusion
unlabeled for binary benchmarks. OpAI-Bench's verified default
configuration requires integer sentence labels; its separate document
ratio must be a finite fraction in [0, 1]. The two observations are
preserved independently rather than silently coercing a Boolean, float
label, or fractional mixed-origin ratio into ground truth.
The public schema and dataset documentation were checked again on
2026-12-05; the regression fixtures contain only synthetic records.
[MAGE dataset](https://huggingface.co/datasets/yaful/MAGE) ·
[GhostWriter dataset](https://huggingface.co/datasets/TheItCrOw/GhostWriter/viewer) ·
[GhostWriter, LREC 2026](https://aclanthology.org/2026.lrec-1.823/) ·
[OpAI-Bench dataset](https://huggingface.co/datasets/OpAI-Bench1/OpAI-Bench) ·
[OpAI-Bench study](https://arxiv.org/abs/2606.06481)

## Split discipline

Reserve the final evaluation split for measuring the fixed detector and
operating point. Keep data used for training, detector selection, prompt
tuning, threshold selection, probability calibration, and ensemble weights
outside that split. Record the purpose and deterministic partition rule
for each dataset.

Keep each original document, excerpt, and revision in one partition.
Resolve source identifiers according to their dataset's provenance and
preserve the same grouping through export. The split proof counts
connected groups formed by declared identifiers and normalized text.
Sampling from unseen source groups is a separate property of the study.
[Grouped cross-validation guidance](https://scikit-learn.org/stable/modules/cross_validation.html#cross-validation-iterators-for-grouped-data)

Before fitting or scoring, check the original development and evaluation
JSONL files through the CLI, Python, or MCP. Archive the v2 proof alongside
the split files. Read the proof's status and errors before using it as
evidence for a held-out result.
[Grouped split commands](OPERATIONS.md#verify-a-dataset-split)

## Dataset fingerprints

Record the dataset name, upstream revision, retrieval date, license, and
filters. Save the source file digests, sample counts, split method,
and split fingerprints. Give altered inputs a new fingerprint and keep the
earlier inputs available for replay under their original identity.
Filter metadata is a JSON object describing the already-applied selection,
with finite numeric values. The manifest records an independent snapshot
of these criteria; it does not apply the filters to the source file.

## Required metrics

### Discrimination
- AUROC
- AUPRC

### Declared operating points
- TP / FP / TN / FN
- precision
- recall / TPR
- specificity
- human false-positive rate
- false-negative rate

Prefer explicit low-FPR operating points. Aggregate accuracy alone is not sufficient.

### Probability calibration
Only for outputs explicitly defined as probabilities:
- Brier score
- expected calibration error or clearly documented equivalent
- reliability-diagram/bin data

### Abstention
- coverage
- selective accuracy/risk
- FPR/TPR on covered samples
- abstention reasons by slice

### Efficiency
- latency/throughput
- peak memory when practical
- CPU/GPU/runtime environment

## Confidence intervals

Release-quality claims need uncertainty estimates, preferably paired bootstrap or another justified method. Preserve paired structure when comparing detectors on the same samples.

## Mandatory slices

Where metadata exists, report by:
- generator/model family
- domain/genre
- language
- word/token length
- decoding regime
- editing/revision regime
- relevant human writing cohort/style when ethical and supported

Never infer sensitive demographic attributes from text merely to create slices.

## Human false-positive audit

For each proposed operating point:
1. identify the human evaluation population;
2. report sample count/provenance;
3. report FPR with uncertainty;
4. inspect highest-scoring false positives;
5. check clustering by domain/language/length/style;
6. record failure categories without publishing private text.

Do not hide an uncomfortable slice by excluding it.

## Detector comparison

- preserve native scores;
- never compare score magnitudes as if they share semantics;
- compare metrics on the same samples where possible;
- use paired analysis;
- count errors, unavailable results and abstentions;
- state the supported operating regime.

## Ensemble evaluation

Evaluate:
1. each component;
2. a simple baseline;
3. the proposed fusion method;
4. ablations removing each detector family.

Also measure error correlation, prediction correlation, marginal value, missing-adapter behavior and final ensemble calibration.

Averaging detector probabilities is a baseline, not proof of calibrated fusion.

## Robustness

Maintain two categories.

**Benign stability:** meaning-preserving representation changes such as whitespace, Unicode punctuation, line wrapping and markup/list normalization.

**Real-world revision robustness:** benchmark-provided or clearly specified human revision, paraphrase, noise, mixed-origin text and translation where appropriately labeled.

A large shift under benign changes is evidence of instrumental fragility.

## Run manifests

Every serious run should produce a machine-readable manifest with:
- TextForensics git SHA;
- dataset/split fingerprint;
- detector/model/config versions;
- calibration ID;
- threshold policy;
- random seeds;
- environment/hardware;
- timestamps;
- metrics artifact references.

## Calibration artifacts

A calibration artifact identifies:
- score semantics;
- detector/version/config;
- calibration method;
- calibration dataset fingerprint/slice;
- sample counts;
- output semantics;
- metrics before/after calibration;
- creation git SHA/date;
- validity limitations.

A detector or provider version change invalidates the assumption that an older calibration still applies until tested.

## README publication rule

Do not publish accuracy/superiority/state-of-the-art or low-FPR claims unless the exact result is reproducible from a committed run manifest and the evaluation conditions sit next to the claim.
