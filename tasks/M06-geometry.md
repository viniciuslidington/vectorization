# M06 Geometric Reconstruction

M06 depends on the M05 raster trace. It owns `src/logo_vectorization/geometry/`, the optional refinement diagnostic and its tests. M08 can call the v1 refiner protocol and retains the M05 asset as the fallback.

| Requirement | Verification |
| --- | --- |
| GEO-01 | Fit polygon spans under a bounded contour tolerance. Exercise arcs, irregular diagonals and corners. |
| GEO-02 | Reject topology changes, out-of-range paint coverage or overlap changes. Keep compact thin lines and accents. |
| GEO-03 | Verify the original pixel grid and the source-to-local affine. Report path decisions and the parent artifact. |
| GEO-04 | Preserve native PDF outlines. The fitter only handles the supported M05 polygon dialect. |
| Complexity | Measure the aggregate vertex reduction on a fixed synthetic geometric subset and record rejected candidates. |

See the [geometry guide](../docs/geometry.md).
