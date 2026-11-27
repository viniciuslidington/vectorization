# M05 Raster Vectorization

M05 consumes the M03 isolation handoff at `909d028` and owns `src/logo_vectorization/tracing/`, the raster tracing diagnostic and its tests. M06 can compare complexity and improve geometry. M07 and M08 consume the candidate, source crop and mask.

| Requirement | Verification |
| --- | --- |
| RAS-01 | Trace the original crop with its background policy, preserve transparent and semitransparent pixels, convert an embedded ICC profile and reject malformed color profiles. |
| RAS-02 | Compare clean colors and holes and check bounded palette behavior on compressed JPEG and gradient fixtures. |
| RAS-03 | Use VTracer on independent masks. Preserve one-pixel details, check optional polygon fallback and verify deterministic SVG and budget failures. The [two-preset study](../benchmarks/m07/evidence/tracing-presets.json) evaluates the same 12 variants with both modes and records their independent quality outcomes. |
| RAS-04 | Validate editable paths, no raster or text elements, and original crop, mask and engine provenance. |
| RAS-05 | Compare rendered pixels independently and record elapsed time and path complexity. Surface quality issues without approving the asset. |

See the [tracing guide](../docs/tracing.md) and [project state](../docs/PROJECT_STATE.md).
