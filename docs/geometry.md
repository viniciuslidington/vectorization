# M06 Geometric Refinement

M06 optionally reduces the vertex count of M05's closed polygonal contours. It fits polygons to the original outline and keeps the baseline if the fit or safety checks fail. Native PDF paths and glyph outlines remain authoritative. The current fitter does not infer fonts or impose symmetry.

## Inspect both candidates

```sh
uv sync --locked --all-extras
uv run --locked --all-extras python scripts/inspect_tracing.py input.png outputs/geometry --verify --refine
```

The diagnostic writes the original trace and, when accepted by the geometry guards, a separate refined SVG and preview named by their SVG digest. `tracing.json` records each path decision, comparison metrics and the refined filenames for the current run. The original asset remains available in the artifact store. The refined vector records its parent SVG digest and key, source paint memberships, and the original/retained vertex count for each paint in source order.

## Handoff and acceptance guards

`PolygonRefiner(store).refine(asset, evaluation_reference, config)` implements the v1 refiner protocol. Use `refine_with_report` for local guard results. The supported input is an unflagged M05 asset and the original aligned, untagged sRGB crop. The reference must identify the same logo, crop digest, page region, source-to-local mapping and background policy. Missing, mismatched, ICC-tagged or oversized input keeps the baseline. The geometry check runs at the original crop resolution independently of the broader M07 render configuration.

- The optional `options.geometry.tolerance_px` defaults to 0.65 source pixels and accepts values above zero through one. The fitter preserves existing corners when replacing their arcs would exceed tolerance. Each replacement chord shares the original span's endpoints. Source points must stay inside its tolerance capsule, which bounds distance in both directions for that span.
- Contour checks preserve ring roles, containment and orientation and reject fitted self-intersections or contacts between rings. Per-paint rendered coverage must keep IoU ≥ 0.99 at the original pixel grid. The fit checks one-to-one matching of 8-connected foreground components and 4-connected holes for each changed paint and for the final silhouette. Changes to overlap with other paint coverage are rejected at that grid. Paint order, fill rules, fills, and opacity carry forward.
- The whole candidate must stay within 0.003 of the baseline foreground IoU and RGB appearance error relative to the original crop, meet an absolute IoU of at least 0.95, and overlap the baseline silhouette at IoU ≥ 0.995. RGB appearance error is the greater of the normalized mean absolute errors over black and white backdrops. When the reported baseline IoU lies on the 0.95 floor, the absolute floor still applies. The optional step also requires a smaller SVG.
- These are local fit checks. Independent formal evaluation, calibrated thresholds, and normalized Bézier complexity belong to M07. The M06 diagnostic counts polygon vertices and excludes closure commands.

Artifact and rendering work is bounded by reference size and path count. The deadline is checked between store reads and processing steps. A store read or native render already in progress can outlast the deadline.
