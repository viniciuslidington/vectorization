# M05 Raster Vectorization

M05 consumes a v1 `IsolatedLogo` with route `raster_tracing` and an original-resolution PNG crop from M03. It returns an editable SVG candidate with source and palette provenance. Keep the M03 crop and analysis mask alongside the candidate for M07.

## Inspect a raster document

```sh
uv sync --locked --all-extras
uv run --locked --all-extras python scripts/inspect_tracing.py input.png outputs/tracing --verify
```

Use a regular input file and a new output directory for each run. The diagnostic stages its files, reserves the destination exclusively and publishes `tracing.json` last. It writes the SVG, unchanged raster crop, an optional independent SVG render and the report with timing, path counts and candidate issues. The program keeps the file and generated results local. Use a PNG, JPEG, WebP or other supported source routed to raster tracing by M03.

```python
from logo_vectorization.tracing import VTracerRasterTracer

asset = VTracerRasterTracer(store).trace_raster(isolated_logo, config)
svg_bytes = store.resolve(asset.svg)
```

## Color, transparency and topology

- Work on the M03 crop grid without resampling, smoothing or using a lower-resolution analysis mask to delete pixels. ICC-tagged crops are converted to sRGB with the embedded profile. Untagged crops use sRGB with explicit provenance. An unreadable or unsupported profile triggers a typed diagnostic.
- Build a bounded palette. Preserve exact colors when they fit. For a broader source histogram, group nearby colors and use representative source colors from the most common groups. Estimate stable alpha levels from local agreement and keep transparency as a separate layer. Large color or opacity approximation yields a candidate warning for review. Native gradients and continuous alpha can exceed the flat-color baseline.
- Trace each assigned color and nonzero opacity independently with VTracer's binary mask mode. Use closed editable paths and even-odd fill for holes. The default `none` mode follows pixel contours with speckle filtering disabled. Optional `polygon` mode retries a layer in pixel mode if a contour degenerates. Smaller geometry remains a separate M06 evaluation target. The worker emits a constrained SVG with path geometry and trusted numeric transforms.
- Preserve source pixels and the background policy selected by M03. The handoff records the crop and mask digests, engine and settings, palette, alpha levels, path count and path command count. Path commands are a reproducible complexity indicator for M06. They are not a normalized count of Bézier control points.

Tuning options use `options.tracing.*`. Defaults are `max_colors=8`, `color_merge_distance=18` in RGB units, `max_pixels=4194304`, `max_working_bytes=100663296` (96 MiB) and `mode=none`. The worker estimates tracing memory separately from the decompression budget and also enforces pixel, path and time budgets. VTracer 0.6.15 is optional through the `tracing` extra and reports the MIT license. [VTracer Python package](https://pypi.org/project/vtracer/0.6.15/) · [VTracer source](https://github.com/visioncortex/vtracer)

### Alternative traces for opaque images

If the default trace hits its resource limit before producing an SVG, the pipeline can try a compact grayscale trace. This requires a foreground mask, a preserved background and opaque, high-contrast, nearly neutral artwork on a uniform light background. The retry uses overlapping grayscale bands to reduce commands while retaining the foreground mask. It shares the original time and path budgets, and the evaluator checks the result against the original crop.

The baseline pipeline can run one extra attempt after the default trace fails evaluation. The source must be JPEG or PNG with a preserved background and the same verified foreground mask used by the evaluator. The worker requires an opaque crop, aligns the mask to the crop, checks for a consistent background, and assigns each source pixel to a color from the same foreground or background class. The second attempt uses up to 16 colors and keeps the original crop and mask digests in its provenance.

For a confirmed raster frame, the initial trace can preserve the enclosed background even if the requested output is transparent. After that trace passes evaluation, the pipeline fills the detected enclosure to recover its silhouette and clips the SVG to the outer contour. A second evaluation compares the clipped SVG with a raster of the original crop clipped to the same outline. Pixels in the enclosure retain their original paints. An opaque frame with an explicit transparency request needs the clipped candidate to pass before it can be downloaded.

The evaluator compares the new SVG to the original reference using the existing requirements. It replaces the first candidate only when the new candidate passes. The attempt shares the instance and document deadlines and respects explicitly configured tracing presets. [Investigation and implementation results](raster-evaluation-study.md)

For an opaque JPEG with a preserved and verifiable background, a failed evaluation can also trigger an opaque layered trace. The worker paints a base, then stacks cumulative color masks ordered by distance from the background color. Adjacent paints blend over an opaque layer at shared edges. The candidate keeps the original crop and must pass the same evaluation thresholds. [Color tracing and topology study](pesquisa-vetorizacao-cores-e-topologia.md)

## Evidence and downstream evaluation

The unit fixtures cover transparent color shapes at two scales, compound holes, a one-pixel stroke, isolated accents, semitransparent fills, a tagged crop, a compressed JPEG and an unsupported gradient approximation. Clean flat-color fixtures compare the unchanged source pixels against an independently rendered SVG. The `--verify` diagnostic reports aligned block SSIM and foreground IoU when an unchanged sRGB reference occupies the same canvas. It reports zero Delta E00 only when identical eligible pixels make that value exact. It leaves other color measurements for M07. A candidate with a quality warning should remain in review until M07 evaluates it under approved thresholds.

### Two-preset comparison

The M07 evaluator compared `none` and `polygon` on the original four identities, each in clean alpha, half-resolution and JPEG form. Each case used identical source, reference and mask bytes, and the experiment evaluated exactly two traces. Both presets passed two clean controls. The pixel-contour preset kept two clean shapes in review. The polygon preset reduced those path counts but failed required visual or topology checks on both, including foreground IoU dropping from 1.000 to 0.9445 on the development chevron. Neither preset produced an approved degraded-case SVG. For the development square-ring JPEG, the polygon output included alpha, so M07 also compared a black composite under its existing transparency policy. The SSIM values for that pair reflect those different composite sets. Keep the pixel-contour default. [Per-case evidence](../benchmarks/m07/evidence/tracing-presets.json)

```sh
uv run --locked --all-extras python -m benchmarks.m07.trace_presets outputs/acceptance-tracing-presets
```
