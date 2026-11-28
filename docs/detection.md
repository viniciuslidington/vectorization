# M02 multi-logo detection

M02 consumes M01 pages and returns the v1 `DetectionResult`. `BaselineDetector` implements `LogoDetector` and uses source geometry for vector and mixed native inventories. For image-only foreground, it uses the preview and publishes a binary crop mask for each candidate through the caller's artifact store.

## Inspect an input

```sh
uv sync --locked --extra ingestion --extra detection
uv run --locked --extra ingestion --extra detection python scripts/inspect_detection.py input.pdf outputs/detection
```

The diagnostic writes the original page preview, a preview with instance boxes, individual raster masks when available, and `detection.json`. Teal boxes represent confirmed candidates. Orange boxes require review. For private input, keep both the input and its output local.

```python
from logo_vectorization.detection import BaselineDetector

detector = BaselineDetector(store)
results = tuple(detector.detect_logos(page, config) for page in document.pages)
```

Pass the same store used by ingestion. Native inline inventories also work with `BaselineDetector()`. Raster and external inventories require an artifact store. External inventories are JSON arrays of v1 `VisualComponent` values.

## Grouping and handoff

- The native pass works in aspect-correct coordinates, finds whitespace cuts, and uses local gaps, alignment, overlap and relative scale to group parts. Detached taglines, accents and narrow neighboring letter shapes can be grouped. Tight spacing between comparable symbols without clear ownership and uncertain partial overlaps produce review candidates. Primary membership remains disjoint. An evidenced first, opaque, nearly page-wide vector rectangle is shared composition, while dark foreground components retain their original IDs.
- A row of dense native regions can be grouped by its whitespace when the regions have a common vertical band and inter-region gaps substantially wider than their internal gaps. Layouts without that evidence continue through the local grouping and review rules.
- The raster pass uses alpha on transparent borders or contrast against a consistent opaque border. It computes connected components and applies the same grouping logic. Small unattached parts remain review candidates. The binary PNG mask is cropped in preview pixel space, carries its own affine to the page and preserves holes. When one raster paint hosts multiple logos, each mask identifies its own pixels and the common paint ID is shared. M03 uses the original source and these references for isolation.
- On an image page, a large inset outline with four supported sides and a closed interior can define a single framed candidate. The detector uses the frame's outer bounds and includes its enclosed ink. An isolated, one-pixel line spanning an entire image edge does not expand those bounds. Other ink outside the frame, an open outline or unconfirmed evidence returns to ordinary grouping. The editor uses the detected frame with zero added isolation margin.
- The native PDF adapter now tightens painted bounds for continuous, closed cubic strokes using axis extents from the actual stroke transform. This covers the oversized ring found in the M01 visual check, including anisotropic scale. Other stroke shapes keep the parser's conservative bounds.
- Stable ordering and zero-based instance IDs follow M00. No confidence calibration is available, so `score` is null. Unknown background, unresolved composition and unsupported page types stay distinguishable from an empty result or an exhausted resource budget.

## Configuration and evidence

Detection parameters use `options.detection.*` in `resolve_config`. Defaults are `split_gap=0.62`, `join_gap=0.22`, `attachment_gap=0.48` and `ambiguity_margin=0.12`. Values are relative to local component size. Raster `foreground_tolerance=26` is a channel threshold on 8-bit preview data. `min_component_area=0.00004` marks small raster components as review candidates when they stay unattached. Pair, atom and run limits bound grouping work. Preview dimensions and the page detection deadline follow M00 budget configuration.

```sh
uv run --locked --extra ingestion --extra detection pytest -q -s tests/detection/test_detection_acceptance.py
```

The fixed synthetic acceptance set contains six separate layouts with 25 labeled instances in local PDF and raster fixtures. It reports one-to-one matches at bbox IoU ≥ 0.75, F1, count accuracy and split/merge diagnostics. Review candidates do not count as confirmed detections. This set covers the simple-layout baseline. The private tennis case was verified locally, with independent export and broader M07 evaluation still separate. Textured raster borders, low contrast, large raster layers mixed with native marks, and unresolved PDF clipping or composition can require review.
