# Foundation contracts v1

M00 supplies validated Python value objects, JSON Schema, coordinate helpers, configuration and adapter boundaries. Import models and helpers from `logo_vectorization.core` and adapter protocols from `logo_vectorization.core.interfaces`. Parsers, detectors, reconstruction, renderer integration and export are owned by the downstream targets.

## Local verification

```sh
uv python install 3.12
uv sync --locked
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src
uv run --locked python scripts/generate_foundation_fixtures.py --check
uv build --wheel
```

Run the fixture script without `--check` after an intentional schema or fixture change. It uses fixed, original fixture data, with no source download, random seed, clock or private dataset. The source placeholder and rectangular SVG are authored for this project under the repository license. JSON examples exercise mocked outcomes; the fixture evaluator supplies synthetic metric values. Published examples cover successful, empty, review, unsupported and partial manifests plus configuration.

## Wire format and references

- JSON Schema Draft 2020-12 is packaged at `logo_vectorization/schemas/v1/contracts.json`. The root validates `Manifest`. For other types use the appropriate internal reference, such as `#/$defs/Config`, `#/$defs/Document` or `#/$defs/EvaluationReference`. The Python validators additionally enforce graph invariants, status relationships and numeric rules.
- `Manifest` and `Config` carry integer `schema_version: 1`. Nested values use that contract. Validate bytes with `model_validate_json`. Canonical output from `canonical_json` is UTF-8 with sorted keys, compact separators, explicit defaults/nulls and no trailing newline. The fixture files add one newline. Transport errors at an adapter boundary use `StageError`.
- Artifact keys are scoped logical keys, with ASCII path-like segments. Use a caller-owned resolver. It must enforce storage isolation, byte limits and digest verification at the I/O boundary. Keep local paths, credentials and full source data out of keys, selectors, config options and diagnostics. A `SourceSelector` ties an adapter/version and object token to an artifact and zero-based page. Inline component inventory is checked directly. A consumer of external inventory must resolve and validate it before trusting its references.
- Extensible metadata uses namespaced scalar `Option` values. Use artifact references for structured or large payloads. Keep adapter library objects within their adapter.

## Coordinates and identity

- Page bboxes use normalized displayed coordinates `[xmin,ymin,xmax,ymax]` from the top left, x-right and y-down. Values are finite, within [0,1], and have positive area. Native and local `Bounds` use the same endpoint layout in their own frames without a unit interval restriction. `Page.width` and `height` are displayed dimensions in the given native units. `VectorAsset.view_box` stores endpoints. The SVG exporter writes minimum x, minimum y, width and height.
- A named affine uses `[a,b,c,d,e,f]` with `x′ = ax + cy + e` and `y′ = bx + dy + f`. Use `pdf_to_page` with the effective PDF CropBox and clockwise display rotation, `source_to_display_pixels` with the EXIF orientation, and `local_to_page` for axis-aligned mapped pixel or SVG canvases. Use `then` for composition and `inverse` to reverse a mapping. Preview and original crop each need their own transform. The native PDF round-trip checks use `max(1e-8 native units, 1e-10 × largest coordinate magnitude)` on the tested scales.
- `pixel_bounds` uses half-open pixel edges and floors minima and ceils maxima in the target frame. An explicit `clip=True` returns a clipping warning if an edge changes. Empty crops are invalid.
- The ID helpers use source-byte SHA-256 for documents, zero-based page order, paint order for components and reading-order ordinals for instances. The stable reading-order key uses sorted component/dependency refs, mask hash and producer. Rows use fixed anchors and at least half of the smaller box's vertical overlap. Read rows top to bottom and resolve members left to right, with stable ties. Candidate order is checked separately from ordinal-derived IDs. Boundary edits may renumber instances.

## Outcomes and policies

For M01, `DocumentParser.parse_document(SourceInput, Config)` returns `Document` with ordered pages, native mappings, inventory, support and background evidence. Invalid document input raises a document-scoped `StageError`. For M07, `QualityEvaluator.evaluate(VectorAsset, EvaluationReference, Config)` returns `QualityReport` with renderer settings, reference kind, metric values or unavailability reasons, and status. A required unavailable metric, failed required threshold or critical failure prevents approval. Metrics where lower values are better use a maximum limit.

Detection returns `DetectionResult`, which distinguishes zero results, unsupported pages, failures and pages requiring review. Confirmed detections and review candidates have separate instance statuses. `RunSummary.from_outcomes` derives the aggregate status and counts. Its review count counts instance outcomes; page ambiguity without a candidate remains visible in the page outcome. An approved asset must have a passing report and be listed in manifest artifacts. Review assets may be retained as candidates; the export target owns their publication policy.

Use `resolve_config` with successive override layers. Later values win. The digest includes resolved defaults and sorted stage options. The six baseline budgets come from SPEC-11 and are provisional. The additional component, path-segment, decompression and RSS values are optional fields pending numerical approval. Downstream code must define and enforce the budgets appropriate to its I/O boundary before enabling that path. Resource enforcement, SVG validation and sandbox effectiveness need evidence in their owning targets.

## Dependency and fixture inventory

Pydantic is the only direct runtime dependency, selected for validated immutable models and a generated schema. The locked runtime packages declare MIT (Pydantic, pydantic-core, annotated-types, typing-inspection) and PSF-2.0 (typing-extensions) in their installed metadata. Development verification uses pytest, Ruff, mypy and jsonschema. Downstream parser, tracer, renderer, font and dataset decisions require their own provenance and license review under SEC-04. Public CI uses the repository-authored examples; use the private tennis PDF only when authorized.
