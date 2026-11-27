# M09 Difficult-layout Research

| Requirement | Evidence and status |
| --- | --- |
| AI-01 | Identity-disjoint development, regression and fresh validation families with complete-instance boxes, masks and failure-class reports. The second round includes shadow and mixed-contrast controls. The transfer round adds SVG composites from a second generator with controlled PNG/JPEG pairs. |
| AI-02 | CPU comparison of the M02 detector, the first-round plane mask, source-boundary support and optional foreground tightening. Boundary evidence improved hard F1 in transfer. A subsequent attachment protection routed its known merged candidate to review and preserved the earlier confirmations. High-contrast mask tightening was declined after fresh validation. The CPU Grounding DINO Tiny, SAM ViT-B and Tesseract ablations cover 36 transfer pages and 12 tagline controls. DINO and DINO with SAM improved hard-set F1 and produced seven proposals on blank pages. The tested model arms remain experimental per [ADR-007](../docs/adr/ADR-007-advanced-detection-research.md). |
| AI-03 | The pinned DiffVG CPU build evaluated geometry and geometry plus fill color on the eight M07 low-resolution and JPEG cases. All 16 arms retained the original SVG. See the [reconstruction evidence](../benchmarks/m09/evidence/diffvg-reconstruction-71.json) and [ADR-008](../docs/adr/ADR-008-differentiable-reconstruction-research.md). |
| AI-04 | Synthetic MIT-licensed data and pinned local CPU environments. [Artifact sources](../docs/m09-model-sources.md) record licenses and checkpoint provenance. The [benchmark evidence](../benchmarks/m09/evidence/model-transfer-71.json) records latency, CPU cost and memory. The model packages and weights remain outside the production lock. The research lock advisory check remains a separate acceptance consideration for any future activation. |

See the [benchmark guide](../docs/difficult-layouts.md) for the protocol and [project state](../docs/PROJECT_STATE.md) for measured results and the activation decision.

The research inspection command accepts local PNG, JPEG and WebP files and compares the unchanged baseline, boundary filter and attachment protection through the shared method runner.
