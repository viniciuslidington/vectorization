# SPEC-01 — Product behavior and document intelligence

Target M01 | Depends on M00 | Owner ingestion/. Product requirements apply across the pipeline.

## Product requirements
- PRD-01: User submits PDF, PNG, JPEG or WebP. SVG input is a later capability until a safe parser is approved. Multiple pages and an unknown number of logo instances are supported in the baseline's simple-layout domain.
- PRD-02: A logo is a complete visual identity instance (symbol, lettering, tagline and intentional background); repeated instances of the same design remain separate. No requirement to know brand names or recognize companies.
- PRD-03: Deliver one standalone SVG per approved instance plus manifest and reports; preserve proportions, fills, typography outlines, holes and paint order. An unapproved candidate must be explicitly marked, never passed off as correct.
- PRD-04: Original input immutable. Background removal optional and non-destructive. Do not invent missing details, substitute fonts, or use generative reconstruction in baseline.
- PRD-05: MVP local CLI on CPU, simple separated compositions and flat-color clean raster. Complex overlap, unknown blend behavior, severe degradation and ambiguous identity boundaries may require review. No guarantee for arbitrary photos, EPS or web API in MVP.

## Ingestion requirements
- ING-01: Validate signature and format independently of extension; preflight byte/page/pixel/time budgets per SPEC-11. Reject encrypted files when no supported authorized password flow exists. Normalize EXIF orientation; retain alpha and source color metadata.
- ING-02: Per-page inventory visible native paths, images and text plus relevant transformations, clip/groups, stroke/fill and paint sequence. Avoid counting hidden resources as visible raster; mark unsupported constructs. Classification depends on visible content; background does not turn a scanned logo into a native vector logo at the local routing stage.
- ING-03: Store parser-native references and normalized bounding boxes; preserve source for extraction. Preview used for analysis only. PDF point size is not raster pixel count; choose bounded preview DPI/dimensions independent of page physical size.
- ING-04: Candidate background detection records evidence (coverage, position, order, color/alpha); no destructive removal during ingestion.

## Acceptance
Fixtures: pure vector, raster, mixed page, empty, unsupported effect, rotated/cropped PDF, EXIF and alpha raster, corrupt and oversized input. Assert expected inventory, classification, transform and typed failure. For private tennis sample verify actual parser results rather than hardcoding. Handoff Document/Page/components plus preview transform to M02. M01 does not detect brands or export SVG.
