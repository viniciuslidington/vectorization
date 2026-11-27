# M07 Quality Evaluation and Benchmarks

M07 owns `evaluation/` and `benchmarks/m07/`. It implements the M00 `QualityEvaluator` protocol and consumes M04–M06 artifacts. M08 consumes the per-asset status and chooses among candidates that satisfy their required gates. The benchmark runs M02 independently on authored layout cases.

| Requirement | Verification |
| --- | --- |
| QA-01 | `benchmarks/m07/run.py` generates authored identity families, variants, boxes and masks, records split and seed, and writes linked per-case reports with provenance. |
| QA-02 | Identity, alignment, independent PDF reference, mask-frame remapping, alpha/opaque composition, appearance ROI, and intrinsic viewport checks. |
| QA-03 | Typed acceptance and negative gates, unmeasurable results, producer warning propagation, near-deleted holes, invalid/unsafe SVG, worker timeout and input budgets. |
| QA-04 | Benchmark identity and blank, wrong-color, clipped, deleted-hole and backdrop-only controls. Matching tests cover split, merged and empty layouts, inclusive IoU threshold and maximum cardinality. The local development run records accuracy, latency, RSS and a fixed pixel-grid complexity comparison. |
| SEC-01/02 | Verify digests, format, bounded input, allowed SVG graph, subprocess limits and typed rejection. |

See the [evaluation guide](../docs/evaluation.md) for benchmark commands and the provisional threshold definitions. The held-out evaluation used the frozen provisional policy. All 11 reference controls and the simple-layout detection gate passed. The [project handoff](../docs/PROJECT_STATE.md#m07-handoff) records the thresholds and results.
