# SPEC-07 — Quality evaluation and benchmark protocol

Target M07 | Depends on M00; integrate with M04/M05 as available | Owner evaluation/ and benchmarks/.

## Dataset and reproducibility
- QA-01: Generate synthetic original SVGs and deterministic raster variants (resolution, compression, alpha, layouts, noise). Annotate complete instances and essential holes/features. Split by identity/template family before generating variations to prevent leakage. Private sample is optional to CI and requires authorization. Record seed, source/license, split, annotation version, config digest, dependency versions and hardware.
- QA-02: Fix canvas, transform, rasterizer settings, background and resolution prior to evaluation. Compare original vs candidate under same compositing (or correct reference for intentional background removal); include relevant ROI and multiple backgrounds when transparency matters. No free alignment optimizing test scores. Store actual masks/reference settings. If ground truth unavailable, label proxy metrics; do not claim ground-truth topology accuracy.

## Metrics and gates (proposed)
| Metric | Definition / gate |
|---|---|
| Detection | Maximum one-to-one matching at bbox IoU >= 0.75; F1 >= 0.90 simple held-out; report count accuracy, unmatched FP/FN and split/merge diagnostics |
| Foreground IoU | intersection / union of consistently thresholded masks; native >= 0.99, clean raster >= 0.95 |
| SSIM | on aligned relevant ROI with documented data range and channels; native >= 0.99, clean raster >= 0.95 |
| Delta E00 | matched interior color pixels, exclude antialias boundary by fixed erosion; median <= 3 clean flat-color; also report tails and eligibility |
| Contour distance | symmetric nearest-point distance in declared units; report median and p95; threshold calibrated |
| Topology | expected holes/components, required features and overlap; critical loss blocks pass |
| Complexity | deterministic visible path count and normalized segment/control-point count (define treatment of primitives and closure), bytes; M06 >= 20% reduction on subset |
| Performance | p50/p95 latency, peak RSS, hardware, resolution, warm/cold runs; no SLA before baseline |

For empty masks define and test behavior explicitly; empty candidate for nonempty logo fails regardless of aggregate scores. Detection precision/recall undefined in certain empty datasets must be handled/documented, not silently inflated.

- QA-03: Per-asset report: raw metrics, gate thresholds, unavailable reasons, versions, passed/needs_review/failed, critical failures. A critical feature loss, unsafe SVG, unsupported composition or unmeasurable required gate prevents approval. Score combination may rank valid candidates only, never compensate a failed mandatory gate.
- QA-04: Test identity, wrong color, deleted holes, clipped shapes, blank candidate, merged logos and background-only match. Benchmark CLI writes per-case JSON and aggregate summary; freeze dev thresholds before held-out testing. Proposed refinement budget 3 candidates per logo (configurable, integrator approval); time cap from SPEC-11.

Acceptance: independently tested evaluator and fixtures, reproducible report, thresholds approved before held-out tests, failure detection evidence and benchmark instructions. Handoff protocol to M04–M06 and gate to M08. No fabricated scores.
