# Local acceptance evidence

The local target covers the locked CPU CLI and loopback editor, their quality gates, and the optional research decisions. The [project state](PROJECT_STATE.md) records the implementation handoffs and measured results. Private source files and diagnostic artifacts stay in the ignored local directories.

| Spec | Acceptance evidence |
| --- | --- |
| [SPEC-00](../specs/SPEC-00-foundation.md) | FND-01–05 are mapped to the [foundation task](../tasks/M00-foundation.md). The wheel, locked install, canonical examples, schema validation, bad references, invalid coordinates, deterministic identities and transforms are exercised by the CPU verification commands. |
| [SPEC-01](../specs/SPEC-01-product.md) | The [ingestion task](../tasks/M01-document-intelligence.md) maps ING-01–04 to format signatures, order and content inventory, affine round trips and nondestructive background evidence. PRD-01–05 are exercised through ingestion, separate-logo detection, unchanged source bytes, the gated CLI exports and scoped review for unsupported compositions. |
| [SPEC-02](../specs/SPEC-02-detection.md) | The [detection task](../tasks/M02-detection.md) maps DET-01–04 to blank, detached marks, grid/vertical layouts, ambiguity and masked raster controls. The fixed simple acceptance suite found 25 of 25 marks. M07's separate simple held-out alpha set found 4 of 4 at box IoU ≥ 0.75. The private reference returned four separate instances in visual order and no background candidate. |
| [SPEC-03](../specs/SPEC-03-isolation.md) | The [isolation task](../tasks/M03-isolation.md) maps ISO-01–05 to all four route values, pixel-preserving crops, margin collisions, mixed pages, background roles and inverse transforms. Unsupported composition remains reviewable. |
| [SPEC-04](../specs/SPEC-04-native-extraction.md) | The [extraction task](../tasks/M04-native-extraction.md) maps VEC-01–05 to source paint, nested transforms, clips, strokes, authorized glyph outlines and independent render checks. The private acceptance produced four approved editable SVGs, verified digests, proxy SSIM of 0.99824–0.99953 and foreground IoU of 0.99753–0.99988. |
| [SPEC-05](../specs/SPEC-05-raster-tracing.md) | The [tracing task](../tasks/M05-raster-tracing.md) maps RAS-01–05 to color handling, transparency, thin details, original pixels and render verification. On held-out clean alpha, the pixel-contour traces had foreground IoU 1.00, SSIM ≥ 0.959 and median Delta E00 of zero. One retained a palette warning and stayed in review. The [two-preset report](../benchmarks/m07/evidence/tracing-presets.json) records all clean and degraded results. |
| [SPEC-06](../specs/SPEC-06-geometry.md) | The [geometry task](../tasks/M06-geometry.md) maps GEO-01–04 to bounded polygon fits, permitted affine mappings, topology guards and native-outline preservation. M07 quality-approved fits reduced the fixed development pixel-grid subset from 292 to 118 normalized segments. The separate held-out exploratory pair reduced 404 to 324. |
| [SPEC-07](../specs/SPEC-07-quality.md) | The [evaluation task](../tasks/M07-quality.md) maps QA-01–04 to split-by-identity fixtures, fixed independent references, masks, required metrics and negative controls. All 11 held-out reference controls matched their expected statuses. Ten degraded and clean tracing variants yielded four passes, two reviews and four failures. The [benchmark guide](evaluation.md) records seed 71, measurement rules and commands. |
| [SPEC-08](../specs/SPEC-08-integration.md) | The [integration task](../tasks/M08-integration.md) maps INT-01–04 to synthetic PDF and raster exports, document and partial failures, publication, approved refinement selection and deterministic manifests. The CLI revalidated the four private SVGs using the hardened worker. |
| [SPEC-09](../specs/SPEC-09-advanced.md) | The [research task](../tasks/M09-difficult-layouts.md) maps AI-01–04 to annotated difficult-layout datasets, classical and model comparisons, OCR and DiffVG, timing, memory, code and checkpoint licensing. [ADR-007](adr/ADR-007-advanced-detection-research.md) and [ADR-008](adr/ADR-008-differentiable-reconstruction-research.md) record retaining the default CPU pipeline after those results. |
| [SPEC-10](../specs/SPEC-10-product.md) | The [product task](../tasks/M10-product.md) maps APP-01–04 to five browser scenarios covering a four-candidate fixture, edits and selected job, matching downloads, partial outcome, comparison, cross-workspace denial and unsafe upload. |
| [SPEC-11](../specs/SPEC-11-security.md) | The [security guide](security.md) maps SEC-01–04 to worker process isolation, resource limits, feature rejection, unsafe SVG validation, atomic publication, private-file practices, tenant isolation and the dependency inventory. The local sandbox probe checks read/write blocking, TCP and UDP, execution denial, and functioning input and output streams. |

## Verified runs

The full Python suite passed 260 tests on macOS ARM64 and 260 in an offline Linux ARM64 container. The Linux run also passed Ruff, mypy and fixture drift verification. A full-system QEMU guest running a Debian x86-64 kernel passed nine focused sandbox and ingestion-limit tests with Landlock ABI 6 and libseccomp 2.6.0. The browser suite passed five tests using the production frontend. The final held-out evaluation reproduced all 21 reference reports and their case artifacts and passed the simple detection gate at F1 1.00.

## Reproduce the local checks

```sh
uv sync --locked --all-extras
uv run --locked --all-extras pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked --all-extras mypy src
uv run --locked python scripts/generate_foundation_fixtures.py --check
uv lock --check
```

Use the [product guide](product-api.md#browser-editor) for the Playwright tests and local editor. For a local authorized document, run `logo-vectorize inspect` to see the candidates, then `logo-vectorize process` with a fresh output directory to obtain the manifest and approved SVGs. The [CLI guide](pipeline.md) describes exit codes, review candidates and file layout. The packaged [CI workflow](../.github/workflows/ci.yml) runs these checks on a CPU runner.

The local acceptance uses four approved SVGs for the authorized reference PDF, a separate synthetic raster export, and a verified loopback browser flow. Difficult mixed layers and native transparent cases without an independent reference can remain in review. Hosted CI history and deployment-specific load, security and distribution review are outside the local runtime evidence.
