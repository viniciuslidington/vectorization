# Project state

This file records the current implementation and verified handoff evidence. See the linked module contracts for acceptance details.

| Target | State | Gate / next action |
|---|---|---|
| M00 | implemented and verified locally | [v1 contracts](foundation/contracts-v1.md) at `6365489`. Hosted CI evidence pending. |
| M01 | implemented and verified locally | [Ingestion handoff](ingestion.md) at `7b3ff8f`. The private input parsed locally during M02 verification. Hosted CI evidence pending. |
| M02 | implemented and verified locally | [Detection handoff](detection.md) at `9369548`. Four complete candidates on the private reference. Hosted CI evidence pending. |
| M03 | implemented and verified locally | [Isolation handoff](isolation.md). Private reference routed to native extraction. Hosted CI evidence pending. |
| M04 | implemented and verified locally | [Native extraction handoff](extraction.md). Four private SVG candidates and independent render comparison. Hosted CI evidence pending. |
| M05 | planned | Consumes M03 raster isolation. See the specification index. |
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

## M03 handoff

2026-11-27. Local implementation based on `9369548`. The locked macOS ARM64 run on Python 3.12.14 passed 121 tests, including eight isolation checks. Covered original pixel equality, EXIF orientation, mask retention, local coordinate inverses, safe margins and all four routes. Ruff, mypy, uv lock and foundation fixture checks passed. The installed wheel isolated a raster mark at source resolution in a fresh environment.

The private PDF produced four non-overlapping isolation regions routed to `native_extraction` under both `preserve` and `transparent`. The source selection preserves or omits the shared backdrop as requested. The reports and previews stayed local. The v1 wire schema stays compatible. M04 and M05 consume `IsolatedLogo` and can decode its composite selector with `read_selection`. Embedded image crops use the supported simple placements described in the [isolation guide](isolation.md). Independent SVG and raster reconstruction quality remain downstream gates. See the [M03 task](../tasks/M03-isolation.md).

## M04 handoff

2026-11-27. Local implementation based on `9369548` and the local M03 handoff. The macOS ARM64 run on Python 3.12.14 passed 132 tests, including 11 extraction checks. The installed wheel exported a selected PDF path as SVG in a fresh environment. Tests cover selected versus neighboring paint, opacity, dashes, clipped even-odd geometry, rotation, nested Forms, nonuniform transforms, authorized font outlines and rejected resources. The v1 wire schema stays compatible.

The private reference yielded four standalone editable SVG candidates, both with the original backdrop and with the separately selected backdrop omitted. The unchanged backdrop comparison used PyMuPDF 1.28.2 for the PDF, resvg-py 0.5.0 for SVG and matched canvases with a 960 px longest edge. Mean RGB block SSIM ranged from 0.99750 to 0.99944 and foreground IoU proxy from 0.99775 to 0.99989. The metrics are local diagnostic evidence. Broader quality approval belongs to M07/M08. The private PDF and outputs remain local. See the [extraction guide](extraction.md) and [M04 task](../tasks/M04-native-extraction.md).

## Handoff log template
Date / target / commit / changed contracts / tests and actual results / benchmark evidence / blockers / ADRs / next target. Update after each reviewed PR; do not overwrite evidence with estimates.
