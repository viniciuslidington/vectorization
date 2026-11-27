# ADR-008 — Retain the original trace after the tested DiffVG fits

Status: research decision for the measured M09 reconstruction configurations.

The study uses the frozen M07 four low-resolution and four JPEG cases. Development and held-out identities remain separate. Each trial starts from the original M05 polygons and paint order. DiffVG CPU differentiates the source-pixel loss with respect to their vertices. The second arm also fits each existing fill color. The budget permits at most 0.45 source pixels per vertex and axis, a color-channel change of 0.035 on a 0–1 scale, and 20 evaluated iterations with 2 × 2 raster samples per pixel. The shape count, point count, layer order, fill rules and alpha stay fixed. A bounded worker receives only the verified degraded raster and original SVG. High-resolution reference images and masks are reserved for the separate M07 evaluation.

An experimental candidate must retain vector topology and raster components and holes, preserve the original complexity counts, and improve source fit under the independent renderer. Selection also requires a passing M07 report and a gain of at least 0.01 in SSIM or foreground IoU, with at most 0.002 loss in the other metric. Existing trace warnings remain in the report. Any failed check preserves the original SVG bytes.

Both modes kept the original on all eight cases. The JPEGs favored the initial step and their original paths already fell outside the vector topology guard. Five fitted low-resolution variants achieved passing numeric gates and remained in review because of the inherited palette warning. One fitted low-resolution variant failed the numeric gates. There was no approved gain on this corpus, so DiffVG stays out of the runtime dependency lock and processing pipeline.

The research code and command are in the [benchmark guide](../difficult-layouts.md#cpu-differentiable-reconstruction). The [case evidence](../../benchmarks/m09/evidence/diffvg-reconstruction-71.json) records scores, provenance, runtime and output digests. The [source notes](../m09-model-sources.md#verified-cpu-build-on-macos-arm64) document the pinned Apache-2.0 renderer and local build changes.
