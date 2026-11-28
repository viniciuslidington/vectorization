# M07 quality evaluation

Run the local development benchmark from the repository root.

```sh
uv sync --locked --all-extras
uv run --locked --all-extras python benchmarks/m07/run.py --split dev --seed 71 --output outputs/m07-dev
uv run --locked --all-extras pytest -q tests/evaluation
```

Open `outputs/m07-dev/summary.json` for detection, quality gates, complexity and performance. Its `case_reports` entries lead to `case.json` files beside the authored SVG, actual input, comparison raster, mask and candidate SVG when available. Alpha and JPEG cases also contain the annotated multi-logo source sheets. Negative controls should fail. The CLI returns a nonzero code when a control's measured status differs from its expectation. Trace failures and product gate failures remain reportable results.

The MIT-licensed fixtures are original synthetic designs. Identity families and the simple-layout selection are fixed before variants are generated. The default seed determines placement jitter and additive RGB noise. The isolated variants cover retained transparency, a 48 px source for a 96 px evaluation, JPEG quality 60 with 4:2:0 subsampling, bounded RGB noise of ±6, and a binary pixel grid for M06. Per-sheet boxes come from the authored geometry and placement. Per-asset masks come from the authored master on the comparison grid with annotated hole counts. The M05 benchmark supplies the full fixture canvas as the known isolation region. It runs M02 separately on layout cases so a detection miss still appears in the aggregate. The benchmark records the configuration digest, annotation version, hardware, software versions, reference transforms, masks, backgrounds, raw metrics and provisional thresholds.

The provisional policy follows SPEC-07 and was fixed before development and held-out evaluation. The held-out simple alpha-layout gate passed. Keep the same seed and locked dependencies when reproducing the result in a new output directory. See the [project state](PROJECT_STATE.md) for the held-out results.

```sh
uv run --locked --all-extras python benchmarks/m07/run.py --split held-out --seed 71 --output outputs/m07-held-out
```

## Input and outcome

`RasterQualityEvaluator.evaluate(asset, reference, config)` implements the v1 `QualityEvaluator` protocol. M04–M06 supply a `VectorAsset`, a verified PNG reference on the fixed evaluation canvas, a `ReferenceKind`, and the applicable `BackgroundPolicy`. Pass a grayscale PNG mask for an annotated, opaque reference. The mask may use its own axis-aligned pixel grid. Its affine maps it onto the evaluation canvas with nearest-neighbor sampling. A render of independently selected PDF paint or the original isolated raster may serve as a proxy. Keep selection, backdrop policy and crop consistent with the candidate. The report retains the caller's reference kind.

Reference and SVG transforms are validated before rendering. Changes of crop, translation, rotation, or an intrinsic viewport that disagrees with its viewBox require review or fail the supported SVG check. The evaluation raster may use a fixed axis-aligned resampling with Pillow Lanczos. An ICC-tagged reference is converted to sRGB using relative colorimetric intent. The caller supplies the pinned resvg version and canvas dimensions. If either image has transparency, the evaluator includes black and white compositing backgrounds in addition to up to 16 supplied colors. Unsupported hybrids and references without an independent raster require review.

When isolation explicitly removes a native PDF backdrop, the reference worker replays the selected PDF paint directly into an RGBA pixmap. Its alpha channel supplies the foreground mask in the same pixel grid. The evaluator compares this source render with the independently rasterized SVG on the existing quality gates.

`passed` requires every mandatory metric to be measurable and within its bound. `failed` records a measured gate breach, a critical topology or foreground loss, or an unsafe SVG. `needs_review` records unmet prerequisites, an unsupported comparison, unreadable evidence or producer diagnostics when measurable gates have not failed. An unmeasured required metric carries its reason. M08 can use the status directly as an approval gate.

## Measurement policy

| Metric | Measurement and provisional gate |
| --- | --- |
| Detection | Maximum-cardinality, then maximum-total-IoU one-to-one matching over confirmed boxes at IoU ≥ 0.75. Simple held-out F1 floor 0.90. Split and merge indicators require positive overlap covering at least 20% of the smaller box. Precision and recall are null when their denominators are empty. F1 is null when both sets are empty. |
| Foreground | Alpha ≥ 128 for transparent references. An annotated opaque reference uses the stable median color of its backdrop and a maximum per-channel difference > 16. At least 95% of mask-exterior pixels must support the chosen backdrop model. Without a mask, at least 95% of the canvas border must be below the alpha cutoff before alpha can provide a foreground proxy. Empty union is unmeasurable. Required IoU is ≥ 0.99 native or ≥ 0.95 traced. |
| SSIM | Worst score over the configured composites, using RGB channels and data range 255. The ROI bounds include both masks, nonzero alpha in partially transparent regions, and opaque color changes of at least 8 levels. The window is an odd size of at most 7 with 3 px of ROI padding. Required SSIM is ≥ 0.99 native or ≥ 0.95 traced. |
| Color | CIEDE2000 over matched opaque interiors after one-pixel erosion. Report median, p95 and eligible pixel count. Traced candidates require a measurable median ≤ 3. [scikit-image color API](https://scikit-image.org/docs/stable/api/skimage.color.html) |
| Topology | Foreground components use 8-connectivity and enclosed holes use 4-connectivity. Pair regions by overlap, requiring one-to-one correspondence and at least 50% overlap of each paired region in both directions. The gate represents preservation of silhouette components and holes at evaluation resolution. |
| Contour | Bidirectional nearest-edge pixel distances, pooled for p50 and p95. The contour thresholds await calibration. |
| Complexity | Count paint-enabled instances, including local `use` placements and excluding definitions used only for clipping or masking. Visibility is structural and ignores occlusion. Normalize primitives to line and curve segments, count nonzero explicit path closures and count one endpoint per line or arc, two points per quadratic and three per cubic. Rectangles, ellipses and circles use four normalized segments, and rounded rectangles use eight. Report serialized SVG bytes. |
| Performance | Four in-process evaluator trials per case with a separate first-trial profile. The benchmark also evaluates identity controls in fresh Python processes and reports evaluation time and startup/setup wall time separately. Report p50/p95 and runner and terminated-child peak RSS in bytes. No latency SLA. |

The evaluator accepts a bounded, self-contained SVG subset and rejects external links, active XML and unsupported paint nodes. SVG parsing bounds source and expanded nodes and segments. The renderer runs in a fresh local subprocess with the remaining instance timeout and a bounded output stream. The [local worker policy](security.md) restricts filesystem access and networking on macOS and Linux. Linux also limits address space. Raster decode, SVG validation and numerical metrics use bounded inputs and cooperative deadline checks in the parent. A production sandbox and independent validation of deployment limits remain open.

### Dependency inventory

The evaluation extra is optional. The current lock uses Pillow under MIT-CMU, NumPy under BSD-3-Clause with bundled license notices, SciPy and scikit-image under BSD terms, svgpathtools under MIT, and resvg-py under MIT with resvg engine notices. The native integration test uses PyMuPDF under its AGPL/commercial terms. Review the locked wheels and bundled notices before distribution. [Ingestion licensing](adr/ADR-004-ingestion-adapters.md) · [svgpathtools license](https://github.com/mathandy/svgpathtools/blob/master/LICENSE.txt) · [resvg licenses](https://github.com/linebender/resvg)
