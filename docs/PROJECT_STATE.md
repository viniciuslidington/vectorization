# Project state

This file records the current implementation and verified handoff evidence. See the linked module contracts for acceptance details.

| Target | State | Gate / next action |
|---|---|---|
| M00 | implemented and verified locally | [v1 contracts](foundation/contracts-v1.md) at `6365489`. Hosted CI evidence pending. |
| M01 | implemented and verified locally | [Ingestion handoff](ingestion.md) at `7b3ff8f`. The private input parsed locally during M02 verification. Hosted CI evidence pending. |
| M02 | implemented and verified locally | [Detection handoff](detection.md). Four complete candidates on the private reference. Hosted CI evidence pending. |
| M03–M05 | planned | M03 consumes M02. Follow dependencies in the specification index. |
| M07 | planned | Start after M00; parallel benchmark work |
| M08 | planned | Integrate and validate baseline |
| M06/M09/M10 | planned | Optional evolution; do not block baseline |

## Evidence available
Visual inspection: four distinct logos in tennis.pdf. Parser inspection: one page, dimensions 17007.873 x 4251.968 pt, rotation 0, 252 drawing records, zero reported displayed raster images, no extractable text. No validated standalone SVG exports, trained models or benchmark results yet. Original PDF excluded from deliverable. Prior grouping is preliminary and must be reproduced by agents under tests.

## M00 handoff

2026-11-27. Implemented at `6365489` on top of `ba9076a`. On macOS ARM64, Python 3.12.14, 71 foundation tests passed. Ruff lint and format checks, mypy, uv lock verification and the deterministic generator check passed. The wheel installed in a fresh Python 3.12 environment with locked runtime dependencies, and its core package and packaged schema loaded. A CPU CI workflow is present. Hosted CI evidence is pending.

The schema v1, coordinate and identity helpers, config, typed outcomes and mock payloads are ready for M01/M07 handoff after integration. ADR-001 through ADR-003 remain as proposed in the source files. Outstanding downstream decisions include the additional numeric resource caps, adapter license/feature selection, and hybrid export approval. No private PDF or product benchmark was run for M00.

## M01 handoff

2026-11-27. Local implementation based on `6365489`. The locked macOS ARM64 run on Python 3.12.14 passed 95 tests, including 24 ingestion tests covering formats, inventory, background evidence, native bounds, EXIF/alpha, resource limits and typed rejections. Ruff, mypy, the lock check and the M00 fixture drift check passed. The wheel installed into a fresh Python 3.12 environment using the locked ingestion extra and ingested an RGBA PNG through its isolated worker. The optional ingestion extra uses Pillow 13.0.0 and PyMuPDF 1.28.2 under [ADR-004](adr/ADR-004-ingestion-adapters.md). The [M01 task](../tasks/M01-document-intelligence.md) maps coverage to the specification. M02 consumes the released v1 `Document` types through the new adapter. Source files and native parser objects stay behind the artifact store and adapter boundary. The private tennis case was unavailable. Linux sandboxing and dependency distribution review remain open.

## M02 handoff

2026-11-27. Local implementation based on `7b3ff8f`. The locked macOS ARM64 run on Python 3.12.14 passed 113 tests, including 18 M02 checks. The fixed synthetic gate confirmed 25 of 25 instances across six PDF and raster layouts with one-to-one bbox IoU ≥ 0.75. F1 and exact-count accuracy were both 1.00, with zero false positives, false negatives, splits or merges on that set. Ruff, mypy, lock and foundation fixture drift checks passed. A wheel installed in a fresh environment detected four grouped instances in the local synthetic PDF.

The v1 wire schema stays compatible. M03 can consume confirmed native membership and raster masks or consult review candidates. The local diagnostic renders the boxes and saves typed outcomes. A targeted M01 correction tightens smooth cubic stroke extents in the presence of anisotropic transforms, which previously inflated the ring in the demo. Hosted CI remains pending. The synthetic gate covers simple layouts and broader quality measurement belongs to M07. See the [M02 task](../tasks/M02-detection.md) and [detection guide](detection.md).

The private tennis fixture initially returned one review candidate. The first path filled the page and had a thin stroke, so the background heuristic did not register it. Even with the backdrop evidence supplied, glyphs and artwork were fragmented into 14 review candidates. Two independent synthetic regression cases now exercise both failures. The private run returned four confirmed, disjoint instances in visual order with 109, 23, 86 and 33 primary path records. Its first path was shared background. The overlay was visually checked. The private PDF and output images remain local. Native SVG extraction has its own acceptance gate.

## Handoff log template
Date / target / commit / changed contracts / tests and actual results / benchmark evidence / blockers / ADRs / next target. Update after each reviewed PR; do not overwrite evidence with estimates.
