# TextForensics architecture

TextForensics treats AI-text detectors as versioned instruments. A report
records their observations, the evidence available for the source text's
conditions, and the limitations of the assessment. Text alone cannot
establish who wrote a document. [Development contract](AGENTS.md) · [Responsible use](docs/RESPONSIBLE_USE.md)

## From text to evidence

| Stage | Responsibility |
| --- | --- |
| Input | Prepare the selected text representation and record the conditions used for evidence matching. |
| Detector observations | Run the selected adapters and record their version, model, execution mode, native score, categorical verdict or abstention, and any calibrated probability and calibration ID. |
| Assessment | Match held-out evidence to the detector, operating point, and input conditions. The Trust Map reports the applicable evidence, reasons, and limitations. |
| Report | Assemble the observations, family-balanced categorical consensus, probe measurements, and Trust Map. |
| Case export | Store the report and replay context with the input hash. Raw text is excluded by default. |

The default workflow runs locally. Report requests from Python, the CLI,
HTTP, MCP, and the browser use the same builder. An operator can opt into
a supported remote adapter. [Component map](docs/ARCHITECTURE.md#1-component-map) · [Operator commands](docs/OPERATIONS.md)

## Interpret the results

A native score uses its detector's scale and direction. Detector-local
probabilities require matching calibration. A report-level calibrated
probability requires evidence for the exact ensemble and its operating
conditions. Family-balanced consensus groups the categorical votes so
several detectors from the same methodological family contribute one
family verdict. [Detector protocol](SPEC.md) · [Calibration](docs/CALIBRATION.md)

Trust Maps v2 and v3 describe input-specific evidence coverage. States
include `supported`, `partial`, `unknown`, and `out_of_scope`. V3 also
records `stale` coverage. The legacy Verdict Integrity grade is available
only on explicit request as a heuristic migration aid. [Trust model](docs/TRUST_MODEL.md)

Benign probes measure stability across formatting variants of a document.
The observatory compares results across paired probes and detector
versions. Process evidence records available draft or revision history
as a separate, optional source. [Drift observatory](docs/OBSERVATORY.md) · [Case replay](docs/OPERATIONS.md#case-replay)

## Versioned contracts

TFDP/2 defines the current adapter contract. The core accepts and
normalizes TFDP/1 observations. The installed schema catalog describes
the supported payload versions. Named validation checks object structure
and applies consistency checks where the artifact requires them. Use
replay with the source inputs to reproduce measurements and decisions.
[Schema versions](docs/ARCHITECTURE.md#6-schema-versions) · [Python schema examples](docs/PYTHON_API.md#inspect-and-validate-installed-artifact-schemas)

The CPU release handoff records the qualified source revisions, evidence,
and implementation steps still open. [Current release handoff](docs/CPU_RELEASE_HANDOFF.md#current-cpu-result-and-next-implementation-steps)
