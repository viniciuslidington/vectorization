# SPEC-00 — Foundation and inter-module contracts

Target M00 | No dependencies | Owner core/ and tooling | Consumers all modules.

## FND requirements
- FND-01: Installable Python 3.12 package, uv lock, pytest, Ruff, mypy, CPU CI. Commands and deterministic fixture generation documented. External engines are adapters, not core types.
- FND-02: Define immutable or validated typed models and versioned JSON schema. Large binary/XML data may use artifact references with content type and hash; no opaque library objects across stages.
- FND-03: All IDs deterministic within fixed input and configuration. Document identity derives from SHA-256; page index zero-based; component order preserves paint order; instance IDs assigned after deterministic reading order. Do not imply IDs remain stable after manual boundary edits.
- FND-04: Canonical bbox is [xmin,ymin,xmax,ymax], normalized to displayed page [0,1], origin top-left, positive area. Preserve native bbox and affine transformations for CropBox, rotation, PDF user space, raster pixels and local SVG space. Use half-open pixel bounds and floor minima/ceil maxima for clipping. Reject nonfinite values and degeneracy; clip only explicitly with recorded warning. Test forward/inverse transform tolerance in native units.
- FND-05: Scores are heuristic unless calibrated on held-out data. State score kind, method and version. Distinguish no candidates from detection failure and unsupported content.

## Proposed contract fields
| Type | Required information |
|---|---|
| Document | id, sha256, source format, pages, source reference |
| Page | id, index, width/height, native units, content_type, transform, components or references |
| VisualComponent | id, page_id, bbox, kind, source_ref, paint_order, metadata |
| LogoInstance | id, page_id, bbox, component_ids, method, score (optional), score_kind, status, warnings |
| IsolatedLogo | logo_id, source reference, region/mask reference, local transform, local_type, background policy, route |
| VectorAsset | id, logo_id, strategy, SVG artifact reference, provenance, warnings |
| QualityReport | asset_id, metric values or null with reason, limits, evaluation version, status, critical failures |
| Manifest | schema_version, document, instances, artifacts, per-instance errors/status, config digest |

Page content types: vector, raster, hybrid, empty, unsupported. Routes: native_extraction, raster_tracing, hybrid, needs_review. Quality status: passed, needs_review, failed. Proposed error categories: INVALID_INPUT, LIMIT_EXCEEDED, UNSUPPORTED_FEATURE, DETECTION_AMBIGUOUS, EXTRACTION_FAILED, QUALITY_GATE_FAILED, TIMEOUT, INTERNAL_ERROR. M00 fixes precise enum names and serialization; do not add competing contracts.

## Interface boundary

The [v1 contract guide](../docs/foundation/contracts-v1.md) and packaged schema define the implementation. The signatures below show the responsibilities of the stages.

```python
parse_document(source, config) -> Document
detect_logos(page, config) -> DetectionResult
isolate_logo(page, logo, config) -> IsolatedLogo
extract_vector(isolated, config) -> VectorAsset
trace_raster(isolated, config) -> VectorAsset
refine(asset, reference, config) -> VectorAsset
evaluate(asset, reference, config) -> QualityReport
export(results, output_dir, config) -> Manifest
```
Config values versioned and explicit. Recoverable per-instance errors must be typed; document-wide input errors fail early. Avoid filesystem/network I/O inside pure geometry routines.

## Acceptance / handoff
Contract round-trip and invalid inputs; duplicate IDs, mismatched page references, NaN, reversed bboxes; transformations at rotations 0/90/180/270 and crop offsets; repeatability. CI evidence plus sample serialized payloads and mocks handed to M01 and M07. M00 must not build detector or tracer. Approve exact schema and error model before dependent PRs merge.
