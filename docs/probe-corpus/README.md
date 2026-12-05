# Frozen probe corpora

Version 1.0.0 is the committed comparison cohort for longitudinal detector
measurements. The build on 2026-11-07 recorded its sources, sampling
rules, and item fingerprints in the committed manifest.
[Corpus builder](../../scripts/build_probe_corpus.py) · [Observatory operator guide](../OBSERVATORY.md)

## What is committed here

Only the manifest (`v1.0.0/manifest.json`): item ids, slices, content
hashes, counts, sources, licences, the sampling plan, and the dated
current-generator list. **No corpus text is committed** — the corpus
file (`corpus.jsonl`, item id + text + source) and the holdback label
file (`holdback.jsonl`, item id → label) live only in the local cache
at `~/.cache/textforensics/probe-corpus/1.0.0/`. The corpus contains
real text from licensed datasets; it is not a portable output and must
not leak into case files, bundles, or docs. No raw corpus text appears
in any report — item ids + hashes only.

Encode `word_count` and `char_count` as JSON integer tokens such as `12`.
Encode item identifiers and other text metadata as strings. The reader
checks these types before computing the item fingerprint. Use an array
for the items, objects for `sources` and `current_generators`, and an
array of strings for notes. An omitted notes field uses the empty array.
Corpus verification requires a valid `created_at_utc` timestamp with a
zero UTC offset, expressed for example as `2026-11-07T00:00:00Z`.
Numeric metadata in the manifest and JSONL inputs must be finite. A
manifest write that fails to serialize a value leaves the previous file
intact.

Item counts must be positive, and the word count cannot exceed the
character count. When a transformation is recorded, its base digest
must contain 64 lowercase hexadecimal characters and differ from the
transformed text digest.

## Fingerprint

- Version: `1.0.0`, built 2026-11-07T08:38:38Z
- Items: 400 (8 slices × 50)
- `items_sha256`:
  `d451830fb30e1cd2c93dc3107b72daef44405015e1ddd5c0815792878c7b6ac4`
- `holdback_sha256`:
  `6aae27854613d6c5e0afd6001e90a15e33a54dc385f8c132a6e87ee20d45f992`
- `corpus_file_sha256`:
  `54396495892959791d3f858a1e50e72f16f53b8fddfc2587cc606d30f6f7bf70`

## Slices (n=50 each)

| Slice | Source | Filter |
|---|---|---|
| human-native | MAGE validation | human rows, ≥80 words, ≥20 letter-tokens |
| human-short | Beemo train | human rows, 5–99 words, ≥5 letter-tokens |
| ai-current-generator | DetectRL-X test (English) | machine rows, current models (see below) |
| ai-legacy-generator | MAGE validation | machine rows (all MAGE generators 2022-or-earlier) |
| ai-paraphrased | RAID train | machine rows, attack=paraphrase |
| ai-humanized | RAID train | machine rows, attack=synonym (lexical-evasion attack) |
| mixed-origin | OpAI-Bench dev | partial rows, version=v4 (AI sentence ratio 0.5–0.55) |
| benign-transformed | MAGE validation bases | 25 human + 25 machine bases, one deterministic benign transform each (transform + base hash recorded per item) |

Word counts per slice (min/median/max): human-native 82/171/2040;
human-short 8/34/97; ai-current-generator 135/231/862;
ai-legacy-generator 82/203/872; ai-paraphrased 83/211/437;
ai-humanized 80/256/425; mixed-origin 115/270/979;
benign-transformed 80/329/1466. Holdback labels: 225 machine, 125
human, 50 unlabelled (mixed-origin — no binary label exists).

The 80-word floor is the builtin detector's own minimum (it warns
below 80 words); the letter-token floor rejects degenerate rows (a
RAID row whose whole text is one Markdown image link was found and
excluded during the build). The human-short slice is the designated
short-text regime.

The v1 builder sampled 401 MAGE, 801 RAID, 301 Beemo, 601 OpAI-Bench,
and 601 DetectRL-X source rows at deterministic strides. The larger
upstream samples left room for the slice filters. The initial 601-row
RAID trial yielded only 48 eligible paraphrases. Before using this plan
with refreshed upstream data, verify the split totals and record the
versions and verified item digests.
[Frozen sampling record](v1.0.0/manifest.json)

## What is NOT in v1.0.0

- **human-non-native/ESL slice — cut.** No licensed source in the
  resolved set labels ESL ground truth, and inventing ESL labels from
  unlabelled text would be a lie. Resolving an ESL-labelled dataset
  (licence first) is a defined follow-up for the full U3 coordinator.
- **Human-FPR scope.** The 50 items per slice meet the observatory's
  drift-screening minimum. The human-FPR demotion rule requires at
  least 100 human-labeled observations and a Wilson lower bound above
  the configured cap.
- **Cohort size.** The 400-item design was chosen for longitudinal
  screening. It provides limited precision for rare false positives.
  [Interpret the observatory's FPR measurements](../OBSERVATORY.md#interpret-human-false-positive-rates)

## Current-generator list (dated)

Current as of **2026-11-07**: deepseek-v3, gemini-2.5-flash, gpt-4o,
qwen-max (DetectRL-X Binary file models, verified live 2026-11-07).
The monthly current-generator scope measures this frozen subset. A
corpus refresh requires its own version and source records.

## Licences

RAID MIT; MAGE Apache-2.0; Beemo MIT card + CC-BY-NC-4.0 carve-out on
prompts + `human_output`; OpAI-Bench Apache-2.0; DetectRL-X
non-commercial academic research only (strictest reading of the
three-way Apache-2.0 / MIT / paper conflict governs). Beemo and
DetectRL-X items make this corpus **non-redistributable** — local
cache only, never in the repo. MixSet, DetectRL, M4, M4GT-Bench have
no licence anywhere and were not sourced.

## Disjointness

Corpus items are disjoint by content hash from every row measured
for a U1 validation record (verified overlap: zero, re-checked
independently from the corpus files). The observatory is an
independent check on the validation evidence, not a re-measurement
of the same rows.

## Verify / rebuild

```sh
# Freeze check (no network): re-hash every corpus text + holdback
# file and compare against the manifest.
python scripts/build_probe_corpus.py --verify-only

# Rebuild v1 from the sampling plan using the local cache where available.
# The build checks the live viewer split totals before selecting items.
python scripts/build_probe_corpus.py
```

To reproduce the original digests, use the same strided samples and
validation exclusion records. Compare the rebuilt digests with the
committed manifest before using the files as the frozen cohort.

The Python sampling helpers require positive integer sample and split counts.
Viewer page offsets and lengths must be non-negative integers, and the
page length is limited to 100 by the [Dataset Viewer rows API](https://huggingface.co/docs/dataset-viewer/en/rows).
Invalid counts raise `ValueError` before requesting rows; valid strided
indexes still use `i * total // n`. No corpus or sample is regenerated
by this validation change.

Use a new corpus version when changing a frozen cohort. The
module `src/textforensics/probe_corpus.py` implements the manifest,
holdback, transforms and verification; `src/textforensics/probe_metrics.py`
implements the per-run metrics. The installed probe runner uses the
frozen cohort for scoped and full runs. Follow the [observatory guide](../OBSERVATORY.md#cli-reference)
for alerting, registry updates, and scheduling.

## Build a grouped corpus

The builder can retain source-document groups for the same sampling
plan in a local v2.0.0 manifest. Run it on the corpus host with access to
the required datasets and the applicable use rights. It can read
strided samples from the v1 cache and stores new fetches in a separate
cache directory.

```sh
python scripts/build_probe_corpus.py --version 2.0.0
python scripts/build_probe_corpus.py --version 2.0.0 --verify-only
```

The build verifies all three files before publishing the new directory.
Its default location is `~/.cache/textforensics/probe-corpus/2.0.0/`.
If you override the cache location, use the path printed by the
builder. The second command checks the files offline. Use that
directory for the manifest, corpus, and holdback arguments to
`drift run`. Keep its history in a version-specific directory. The
default builder and the committed manifest use v1.0.0.

The v2 manifest maps each item ID to a key in
`source_document_groups`. A known key is the lowercase SHA-256 of
canonical JSON containing the pair `[dataset, document_source_id]`.
The builder records `null` when the adapter cannot establish a source
document identity. A transformed item inherits the identity of its base
row when available. The fingerprint `items_sha256` hashes a canonical
JSON object with the v2 `format`, the `items` sorted by item ID, and the
`source_document_groups` mapping. Here canonical JSON uses sorted keys,
compact separators, and ASCII escapes. The two data files have
independent digests.

Group metadata can inform a separate paired-score diagnostic. Before
using it for inference, check the lineage and justify the assignment
design for the selected probes. The manifest-only `drift corpus-audit`
command counts known groups, unknown assignments, and overlap between
slices.
[Group coverage audit](../OBSERVATORY.md#inspect-source-group-coverage) · [Paired-score diagnostic](../PYTHON_API.md#compare-paired-scores-with-known-source-groups) · [Current alert method](../OBSERVATORY.md#interpret-score-shift-and-verdict-intervals)

### Record and check source revisions

To require a specific Hub commit, pass `--expect-revision DATASET=COMMIT`
when building v2. Use the full lowercase commit ID. Repeat the option
for any of `mage`, `raid`, `beemo`, and `opai_bench`.

```sh
python scripts/build_probe_corpus.py --version 2.0.0 \
  --expect-revision "mage=${MAGE_REVISION}" \
  --expect-revision "raid=${RAID_REVISION}"
```

The viewer's rows endpoint serves the revision available to the service.
On a fresh fetch the builder checks the `x-revision` header on the size
and every row response. A missing or different revision stops the build.
A previously checked sample can be reused from its revision-specific
cache after its sampling plan and digest verify. Sources without an
expected revision can still use the earlier strided caches.
[Hugging Face Dataset Viewer rows API](https://huggingface.co/docs/dataset-viewer/en/rows)

Each v2 slice records a `source_input` with a format, SHA-256 digest,
and upstream revision. For `viewer-jsonl`, the digest covers the
sample's JSONL bytes. An unpinned viewer sample records `null` for the
revision. DetectRL-X uses `dataset-file` and records the verified digest
of the complete local file. The run's manifest-file digest identifies
the source records along with the rest of the manifest. The corpus
fingerprint identifies the selected items and their groups.
The offline `--verify-only` command checks the published manifest,
corpus, and holdback together. It checks the format of each declared
v2 source input and compares the dataset, configuration, and split to
the items in that slice. Earlier grouped manifests can omit these
records. Retain the local input records to audit the recorded source
digests and revision claims.

For an installed TextForensics package, use `drift corpus-check` with
the same three files to verify them before scoring. The preflight uses
the same file checks as `drift run` and leaves run history untouched.
[Installed preflight](../OBSERVATORY.md#prepare-a-frozen-probe-corpus)

In JSONL holdback files, write `0` and `1` as integer literals.
Boolean and decimal literals decode to different Python types and
fail the label check.
[Python JSON decoder types](https://docs.python.org/3.15/library/json.html#json.JSONDecoder)
