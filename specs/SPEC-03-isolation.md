# SPEC-03 — Logo isolation and strategy routing

Target M03 | Depends on M02 | Owner isolation/ | Consumers M04/M05/M08.

- ISO-01: Isolate using selected component IDs or raster mask and bbox. Add configurable safe margin, clamped to page; do not capture neighboring logos. Preserve fine strokes, detached marks, holes and clipping dependencies. When margin collides with another logo, reduce margin or signal review.
- ISO-02: Provide explicit local coordinate transform and inverse. All outputs use local canvas/viewBox while retaining page provenance. For raster maintain original resolution crop and a separate analysis preview if needed.
- ISO-03: Classify local visible content independently of global page type. A logo made of paths on a hybrid page still routes to native_extraction when composition supports it. A raster logo with a shared vector background can route to raster_tracing only when background policy and composition allow.
- ISO-04: Background policies: preserve (default conservative), transparent (explicit and supported removal), needs_review (uncertain). Do not remove all pixels of a color; distinguish outer shared background from intentional interiors and holes. Preserve underlying compositing for partially transparent edges; if de-matting cannot be justified, review.
- ISO-05: Routes native_extraction, raster_tracing, hybrid, needs_review. No execution of tracer or extractor in this module. Unsupported clipping/blend dependencies and unresolved overlapping logos must not be silently cropped.

| Input | Route |
|---|---|
| Supported vector-only local region | native_extraction |
| Supported raster-only local region | raster_tracing |
| Mixed local region with reconstructable layer composition | hybrid |
| Unsupported feature or ambiguous ownership | needs_review |

Acceptance: test all routes, preserved component extents including strokes, non-contamination, explicit background decisions, inverse transform and clipped page edges. Test logo vector inside hybrid page and black foreground on shared background. Handoff IsolatedLogo with provenance, mask/source references and warnings.
