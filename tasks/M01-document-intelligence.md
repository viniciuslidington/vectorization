# M01 Document Intelligence

M01 depends on M00 at `6365489` and owns `src/logo_vectorization/ingestion/` and its synthetic acceptance tests. It validates source bytes, inventories visible paint and evidence, and hands M02 ordered pages, coordinates, previews and source references. Logo grouping, extraction, tracing and the CLI belong to their respective targets.

| Requirement | Verification |
| --- | --- |
| ING-01 | Signature and declared-format checks, JPEG/PNG/WebP fixtures, corrupt/encrypted input, EXIF orientation, alpha and color metadata, byte/page/pixel/decompression and time limits. |
| ING-02 | PDF path/image/text ordering, combined fill/stroke, unused image resources, invisible text, transparent raster, shading and unresolved clipping. Pure vector, raster, hybrid and empty pages. |
| ING-03 | PDF native bounds and all four rotations with an offset crop, large physical PDF with bounded preview, preview-to-page mapping, source selectors and immutable source bytes. |
| ING-04 | Coverage, color, position and paint order for background candidates. Check that previews and source still retain the background. |
| SEC-01–04 | Typed failures for budget violations, encryption and disallowed input actions. Document subprocess isolation, platform limits, fixture provenance and dependency terms. |

The private `tennis.pdf` ingestion check remains pending an authorized copy. See the [ingestion guide](../docs/ingestion.md) for the public API and the [project state](../docs/PROJECT_STATE.md) for evidence.
