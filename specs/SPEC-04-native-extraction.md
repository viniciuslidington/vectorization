# SPEC-04 — Native vector extraction

Target M04 | Depends on M03 | Owner extraction/.

- VEC-01: Convert supported PDF vector geometry to standalone SVG without re-tracing or embedding a rendered crop. Preserve coordinates, order, stroke widths/caps/joins/dashes, fill rules, closure, transforms, opacity and relevant clipping. A drawing-record count is not an SVG path count.
- VEC-02: Resolve required resources and graphics state, including nested transforms and referenced groups. Preserve source glyph outlines. Native text may become paths only with authorized font data and supported mapping; no guessed font. Track unsupported text, shadings, masks, patterns, blend modes or clipping when not faithfully representable.
- VEC-03: Use a local viewBox that includes visible painted extents. Preserve composition and backdrop per isolation policy. SVG must be self-contained, sanitized and editable (no raster image for approved pure vector output, no external fonts or external resources).
- VEC-04: Adapter may use PyMuPDF/pikepdf or alternative after license and feature audit; avoid reconstructing PDF graphics state from bbox alone. Record which features are supported by the adapter. Unsupported cases must yield needs_review/typed failure rather than falsely claim vector preservation.
- VEC-05: Validate with independent rendering, same coordinate mapping and background policy. Maintain provenance to original components and adapter version. Do not run geometry simplification by default on native paths.

## Test matrix
Lines/cubic curves, fill-only/stroke-only, compound holes (evenodd/nonzero), transforms and rotation, clipping, overlapping z-order, opacity, outlines, unsupported gradients/blends, stroke extent, self-contained SVG. Fixtures puramente vetoriais: zero embedded raster, SSIM >= 0.99 and foreground IoU >= 0.99 under SPEC-07 protocol, no critical topology loss. For tennis private test, export four distinct standalone assets and compare to reference regions; do not claim pass based on path grouping alone.

Handoff VectorAsset(native_extraction) and feature support matrix to M08/M07.
