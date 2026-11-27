# M08 Integration, CLI and Export

| Requirement | Verification |
| --- | --- |
| INT-01 | CLI inspection and processing for a synthetic four-logo PDF and an isolated raster ring. Source PDFs are independently rasterized for comparison. |
| INT-02 | One native extraction failure leaves the other three SVGs available, with no fallback to tracing. Ambiguous and invalid inputs produce distinct outcomes. |
| INT-03 | Deterministic file names and reproducible manifests. Verified digests, explicit review export, unsafe SVG rejection and existing-target protection. |
| INT-04 | One optional refinement attempt behind the M07 gates and shared stage budgets. Each candidate is considered for approval only after independent comparison. |

See the [M08 CLI guide](../docs/pipeline.md) and [project state](../docs/PROJECT_STATE.md) for the baseline evidence and limits.
