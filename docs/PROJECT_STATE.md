# Project state

This file records the current implementation and verified handoff evidence. See the linked module contracts and the [local acceptance audit](local-acceptance.md) for verification details.

| Target | State | Gate / next action |
|---|---|---|
| M00 | implemented and verified locally | [v1 contracts](foundation/contracts-v1.md) at `6365489`. Hosted CI evidence pending. |
| M01 | implemented and verified locally | [Ingestion handoff](ingestion.md) at `7b3ff8f`. The private input parsed locally during M02 verification. Hosted CI evidence pending. |
| M02 | implemented and verified locally | [Detection handoff](detection.md) at `9369548`. Four complete candidates on the private reference. Hosted CI evidence pending. |
| M03 | implemented and verified locally | [Isolation handoff](isolation.md) at `909d028`. Private reference routed to native extraction. Hosted CI evidence pending. |
| M04 | implemented and verified locally | [Native extraction handoff](extraction.md) at `909d028`. Four private SVG candidates and independent render comparison. Hosted CI evidence pending. |
| M05 | implemented and verified locally | [Raster tracing handoff](tracing.md). Hosted CI evidence pending. |
| M06 | implemented and verified locally | [Optional refinement](geometry.md). M07 verified a separate pixel-grid subset. Hosted CI evidence pending. |
| M07 | implemented and verified locally | [Quality evaluation](evaluation.md). Held-out simple-layout gate passed using the frozen provisional thresholds. |
| M08 | implemented and verified locally | [Local CLI and export](pipeline.md). Synthetic and authorized private PDF baselines passed. Hosted CI evidence pending. |
| M09 | research complete locally | [Difficult-layout experiments](difficult-layouts.md). Detector, mask, OCR and differentiable reconstruction arms were measured. The tested optional arms stay outside the default pipeline. |
| M10 | implemented and verified locally | [Local editor and API](product-api.md). Browser acceptance passed on synthetic inputs. Hosted CI and production security/load review are pending. |
| SPEC-11 | local controls implemented | [Security verification](security.md) and [ADR-006](adr/ADR-006-local-worker-security.md). The focused sandbox and ingestion limits passed in an x86-64 Linux guest. Hosted CI and deployment review remain open. |
| F0 | implemented and verified locally | [F0 handoff](#f0-handoff) at `6eb60e3`. Next: F1 and parallel F4a. |
| F1 | implemented and verified locally | [F1 & F4a handoff](#f1--f4a-handoff) at `c90803e` / `052d049`. Next: F2. |
| F2 | implemented and verified locally | [F2 handoff](#f2-handoff) at `376c8a5`. Next: F3. |
| F3 | implemented and verified locally | [F3 handoff](#f3-handoff) at `2cc0c20`. Next: F4b. |
| F4a | implemented and verified locally | [F1 & F4a handoff](#f1--f4a-handoff) at `57ea1ca` / `01d0e70`. Next: F4b. |
| F4b | implemented and verified locally | [F4b handoff](#f4b-handoff) at `ec21e62` / `84db951` / `bd51822`. Deferred: F5 launch readiness. |

## Evidence available
Visual inspection: four distinct logos in tennis.pdf. Parser inspection: one page, dimensions 17007.873 x 4251.968 pt, rotation 0, 252 drawing records, zero reported displayed raster images, no extractable text. The following handoffs record the subsequent extraction and synthetic benchmark results. The original PDF and its outputs remain local.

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

## M05 handoff

2026-11-27. Local implementation based on `909d028`. The macOS ARM64 run on Python 3.12.14 passed 140 tests, including eight raster tracing checks. Ruff, mypy, lock and foundation fixture checks passed. A wheel installed with locked runtime dependencies traced a synthetic mark in a fresh environment. The v1 wire schema stays compatible.

The local flat-color demonstration reproduced its transparent PNG crop exactly at original resolution using VTracer 0.6.15 and an independent resvg render. The reported RGB block SSIM and foreground IoU were both 1.00, and exact matching opaque colors give Delta E00 of zero. The candidate contained three editable paths and 1246 path commands. One local trace including worker startup took about 134 ms. These are single-fixture results. The separately tested compressed JPEG used a bounded palette, and a gradient fixture produced a warning for review. M07 owns the broader quality gate. See the [tracing guide](tracing.md) and [M05 task](../tasks/M05-raster-tracing.md).

## M06 handoff

2026-11-27. Local implementation based on `909d028` and the local M05 work. The fixed geometric subset used original-resolution untagged sRGB crops and independent SVG renders. The ring went from 680 to 404 vertices at IoU 0.99828, the irregular polygon from 618 to 334 at IoU 0.99953, and the rounded shape with corners and a hole from 366 to 190 at IoU 0.99967. Aggregate count went from 1664 to 928 vertices, a 44.23% reduction. The already compact thin stroke and detached accent stayed at eight vertices and kept the original asset. These are local polygon vertex counts, pending M07's formal complexity and quality validation.

The diagnostic retained the M05 asset beside each accepted refinement and recorded per-path fit decisions. Native outlines, unsupported or mismatched inputs, and candidates below the geometry guards keep the original vector. The v1 contract stays compatible. See the [refinement guide](geometry.md) and [M06 task](../tasks/M06-geometry.md).

An independent agent review reproduced a four-pixel hole splitting despite near-perfect IoU, a UTF-16 declaration reaching the parser, a prior refined SVG being mistaken for the current result, and redundant store reads after deadline expiry. Targeted regression tests cover one-to-one raster topology, strict UTF-8 validation, per-result filenames and deadline checks between reads. The same reviewer confirmed the fixes and independently matched all 512 binary 3×3 masks against a reference for both connectivity modes. The full local suite passed 151 tests, including 11 geometry tests. Ruff, mypy, the dependency lock and the foundation fixture checks also passed.

## M07 handoff

2026-11-27. Local implementation based on `909d028` and the local M05/M06 work. M07 implements the v1 quality evaluator without a schema change. The synthetic native integration test passed using a PyMuPDF reference raster and a separately rendered M04 SVG. The locked macOS ARM64 run passed 178 tests including the evaluator, matching, native handoff and safety regressions. Ruff, mypy, the dependency lock and the foundation fixture drift checks passed.

The development benchmark used seed 71 and produced 21 cases. A second run reproduced the case metrics and 110 artifacts byte-for-byte, excluding performance observations. The 11 reference controls matched their expected status. The two simple alpha sheets returned 4 of 4 instances, F1 1.00. Two JPEG sheets returned 5 of 6 instances with one false negative, F1 0.909. The ten traced variants yielded four passes, one review and five failures. All ten produced SVG candidates. On the fixed pixel-grid pair, retaining only quality-approved refinements reduced total normalized segments from 292 to 118 (59.6%). The refined chevron kept foreground IoU 1.00 and had SSIM 0.98395.

The evaluation profile at 96 × 96 px measured an in-process warm median of about 354 ms including a fresh render worker on each evaluation (p95 about 412 ms). Two fresh-process identity trials had about 739 ms median wall time including startup and fixture loading. The benchmark runner reported a peak of about 100 MiB. Timings are local measurements. The benchmark used synthetic files exclusively.

The independent review found six cases of incorrect approval, rejection or matching. The corrections have regression coverage and were independently rechecked. M08 should require passing results and provide a separately derived foreground mask for opaque crops. The subsequent integrator continuation authorized running the reserved set with the existing provisional policy. The 21 held-out cases used the same configuration and seed 71. All 11 controls matched expectations. Simple alpha sheets returned 4 of 4 instances and F1 1.00 against the 0.90 threshold. The exploratory JPEG sheets returned 4 matches, 2 false negatives, 1 false positive and 1 merge (F1 0.727). Of the 10 traced variants, four passed, two required review and four failed. The separate exploratory pixel-grid pair reduced 404 to 324 segments (19.8%). The JPEG and held-out refinement observations remain in the report, with the fixed development refinement evidence recorded above. See the [evaluation guide](evaluation.md) and [M07 task](../tasks/M07-quality.md).

## M08 handoff

The local `logo-vectorize` entry point supports JSON inspection and gated processing using the existing v1 contracts. It stages standalone SVGs, quality reports and a manifest in a new directory. It reserves the requested path exclusively and publishes the manifest after the artifacts. The adapter preflight validates config before access to source data. A failed candidate, including an unreadable store artifact at export, leaves independent approved outputs available. Optional refinement evaluates one alternative. Unsupported hybrids and omitted PDF backgrounds pending a matching independent reference stay in review.

The synthetic four-logo PDF returned four approved standalone SVGs with foreground IoU 1.00 and SSIM 0.99972–0.99975. A transparent ring PNG returned one approved traced SVG with IoU and SSIM 1.00 and median Delta E00 zero. The locally authorized private PDF produced four approved standalone SVGs using the original PDF region as a proxy. Foreground IoU was 0.99753–0.99988 and SSIM was 0.99824–0.99953, with matching topology in all four reports. The private source and output remain local.

The locked local suite passed 192 tests. Ruff, mypy, the lock, the foundation fixture check and wheel contents passed verification. The independent reviewer rechecked configuration validation, per-asset export recovery, refinement selection and deadlines. A fresh private rerun reproduced its manifest and all eight delivered artifacts byte-for-byte. The [pipeline guide](pipeline.md) records the CLI, exit codes and output rules. The [M08 task](../tasks/M08-integration.md) maps integration coverage to the spec. Hosted CI and deployment-security verification remain open.

## M09 research handoff

2026-11-27. The annotated hard-layout benchmark contains 72 original synthetic sheets across identity-disjoint development and held-out splits. The local comparison used seed 97, the existing M08 ingestion and M02 detector, and the same source per method. The CPU experiment fits a plane from the opaque border and substitutes a foreground alpha preview during its benchmark trial. Repeated development output matched independently across 183 artifacts after excluding performance values.

Development hard-set F1 rose from 0.571 to 0.730. On held-out sheets it rose from 0.595 to 0.739 (+14.4 percentage points), and simple-control F1 stayed 1.00. The held-out hard set moved from 36 matches, 4 false positives and 45 misses to 51 matches, 6 false positives and 30 misses. Planar texture without compression moved from zero to nine confirmed matches. Textured JPEG produced six additional matches and one additional merge. Close spacing, overlap and nonplanar texture had the same outcomes under both methods. The held-out empty interior-shadow controls exposed one new false positive, and development exposed two.

Held-out hard-case p95 rose from 3.29 ms to 6.31 ms after shared ingestion. Peak combined runner RSS was about 112 MiB on macOS ARM64. Running the experiment involved zero model or service fees. The data cover synthetic variants of one generator, and the JPEG variants also change the layout. The experiment meets the numeric F1 screen and remains benchmark-only due to the confirmed false positives and merge. The [benchmark guide](difficult-layouts.md) and [M09 task](../tasks/M09-difficult-layouts.md) capture the protocol and open research criteria.

The independent reviewer verified the split, matching and reproducibility, and confirmed the correction that makes activation status reflect per-page false positives separately from the F1 screen. The locked local suite passed 199 tests, including seven M09 tests. Model comparison, differentiable reconstruction and their license and resource assessment remain open.

### Boundary evidence follow-up

The second M09 round compared the original preview, the first plane mask, a boundary-supported mask and a tighter high-contrast mask. The first-round held-out sheets became a 36-page regression set. Source digests, annotations and categorical results for the two original methods matched the first-round report. The regression JPEG that previously merged two marks returned four confirmed detections with boundary evidence. On the textured JPEG class the count moved from six to eight matches, with the additional merge removed. The boundary mask also eliminated the known blank-shadow false positive.

The fresh validation set used 51 pages from three new identity families, including 45 hard pages. The boundary arm yielded F1 0.847, up from 0.443 for the baseline and 0.756 for the plane mask, and matched all 18 simple instances. Empty shadow controls produced five false positives with the plane mask and zero with boundary evidence. Confirmed merges were 3 for the baseline, 4 for the plane mask and 3 with boundary evidence. On the hard cases, the first validation run measured p95 of 2.78 ms for the baseline, 6.65 ms for the plane mask and 10.76 ms for boundary evidence. Combined runner peak RSS was about 116 MiB.

The tightened-mask arm delivered F1 0.591 with 85 false positives and five confirmed splits. Weak and mixed ink accounted for 82 of its false positives. The split check was added to the recommendation after observing this fragmentation. The candidate algorithms and F1 thresholds stayed fixed. The boundary-supported arm remains a candidate for additional validation. The tightened-mask arm was declined. Recovery on authored raster sheets does not establish performance on real brand artwork.

The independent reviewer verified reproducibility and reproduced a separate failure in which a weak mark disappeared beside a strong mark. A component without a core now keeps its full edge-supported mask, with a regression test confirmed by the reviewer. The locked local suite passed 205 tests, including 13 M09 checks. The [benchmark guide](difficult-layouts.md) records the comparison and report semantics.

### Transfer to independently authored SVG composites

The third M09 round used 36 sheets based on nine original SVG marks in three distinct layouts. The generator renders transformed SVGs to three raster sizes, then composites them with flat backgrounds, chromatic ramps, shadows or distractors. PNG/JPEG pairs use identical pre-encoding pixels and mask annotations. The format-2 report records both source and pre-encoding digests. The original 36-case regression set kept its source hashes and annotations.

On the 30 hard transfer sheets, confirmed detections increased from 0 of 72 with the standard detector to 5 with the plane mask and 22 with boundary evidence. Hard F1 was 0.000, 0.128 and 0.463 respectively. All three arms scored 0.714 on the six simple controls, confirming 10 of 18 marks. Boundary evidence produced zero confirmed detections on six blank controls, all of which remained in review. On one positive page with a dark paper swatch, it merged all three marks into one confirmed candidate. The recommendation for this corpus is to keep the boundary method outside the production pipeline.

At normal resolution and across three PNG/JPEG pairs, boundary F1 declined from 0.615 to 0.364 after JPEG encoding. The three half-size pairs scored 0.364 in both formats. Hard-case stage p95 after shared ingestion was 5.80 ms for the baseline and 38.88 ms for boundary evidence. Combined peak runner RSS was about 187 MiB on macOS ARM64. These are measurements on synthetic compositions from three layouts.

The independent review confirmed that mask geometry comes from the transformed render and that encoding pairs share source pixels and annotations. The pair report now rejects any missing counterpart. A separate replay matched the 36 transfer reports and 174 binary artifacts, excluding performance observations, and confirmed unchanged reports for the 36 historical regression cases. The locked local suite passed 210 tests, including 18 M09 checks. The [transfer protocol](difficult-layouts.md#transfer-to-a-second-synthetic-generator) describes the corpus and pairing.

### Ambiguous attachment review

The boundary-masked swatch case contained a separate compact component of 94 × 97 px and a dominant component of 280 × 217 px. M02 interpreted the 15% bounding-area ratio and 42 px gap as a strong attachment. The experimental guard sends compact, clearly separated components attached to a substantially larger component to review. It keeps candidate geometry and ownership evidence and exports the exact review-mask bytes and raster transform.

Across 36 transfer pages the guard kept 22 hard matches and 10 simple matches. The one confirmed merge became one candidate in review, and hard-set F1 changed from 0.4632 to 0.4681. The 51 earlier validation pages kept 91 hard and 18 simple matches, with three confirmed merges under both methods. The 36 older regression pages also kept their metrics. This establishes that the targeted case can be intercepted and that the examined corpora retained their confirmed true matches. The known merged candidate remains intact for review.

The review confirmed the original M02 grouping relation and the preservation of IDs and unaffected confirmations. A separate reviewer run verified the exported 416 × 217 PNG digest and its affine mapping to the candidate box. The locked local suite passed 215 tests, including five direct attachment checks. The guard is specific to detached components with asymmetric size and separation. The [experimental protocol](difficult-layouts.md#review-for-ambiguous-attachments) records its scope.

### Local inspection

The local M09 inspection CLI accepts PNG, JPEG and WebP. It runs the baseline, the boundary filter and attachment review through the same method runner as the benchmark. It publishes a three-panel overlay, typed detection results, the original preview, any applied foreground preview and the exact masks for candidates moved to review. Sources and diagnostics stay local. The JSON is published last in a new output directory.

On the known synthetic swatch, the baseline reported one candidate in review, the boundary filter confirmed the merged group and the guard kept its ID and box while sending it to review. The post-refactor transfer run reproduced all 36 categorical reports and 190 PNG artifacts. The independent reviewer verified EXIF orientation and resized overlay alignment, mask digests, and exclusive publication when two local runs chose the same output directory. The locked local suite passed 222 tests, including seven inspection checks. The [inspection guide](difficult-layouts.md#inspect-a-local-raster-file) documents supported inputs, output files and exit codes.

### CPU model and OCR ablations

The research runner measured 36 transfer sheets and 12 authored text controls with pinned Grounding DINO Tiny, SAM ViT-B and Tesseract. DINO matched 70 of 72 hard marks at box IoU 0.75. SAM increased the count to 71. Both arms produced seven predictions on six blank pages. DINO on its own and fused with the classical candidates stay outside the default pipeline. On 70 matched DINO boxes, SAM increased mean mask IoU from 0.474 to 0.914 relative to a filled rectangle. On 20 matched guarded classical regions, the existing masks averaged 0.957 IoU and SAM averaged 0.945. Tesseract recognized the synthetic text but its addition to confirmed classical regions changed no detection outcomes. The supported geometry attached all three intentional taglines and three identical distractor captions when given an oracle symbol region.

DINO p95 was 793 ms, SAM image encoder p95 was 1,940 ms, and OCR p95 was 112 ms on hard pages after ingestion. The CPU runner peaked at 3,675 MiB RSS. Weights and processor artifacts were verified against immutable files and remained in ignored local storage. Inference used local files, with no image upload. The optional environment has advisory findings and remains separate from the runtime lock. The independent reviewer verified the SAM prompt coordinates and rechecked the per-page activation guard, white alpha compositing, model digests and alignment of classical masks. All 36 synthetic pages matched across two white-composited runs for detection and model mask observations. The locked development suite passed 257 tests including 11 new research checks. The [benchmark report](../benchmarks/m09/evidence/model-transfer-71.json) and [ADR-007](adr/ADR-007-advanced-detection-research.md) record the conditions and decision.

### CPU differentiable reconstruction

DiffVG fit the four M07 low-resolution and four JPEG degraded cases in two modes. The workers received staged copies of the hashed source pixels and baseline SVG only. The parent evaluated results independently with the fixed M07 references. Three low-resolution cases produced two experimental SVGs each. Five variants improved numerical metrics while retaining the tracing palette-review warning, and the remaining variant failed the required metrics. The locked suite passed 260 tests, including three reconstruction guards. The JPEG fits preferred the initial geometry and the original paint graphs included paths outside the topology guard. Across all 16 trials, the selected SHA-256 remained the baseline. An independent rerun matched the six experimental SVG hashes, iterations and their quality reports. The per-case p95 was 2,070 ms and 3,887 ms for low resolution and JPEG, and peak worker RSS was 366 MiB. The [machine-readable evidence](../benchmarks/m09/evidence/diffvg-reconstruction-71.json) and [ADR-008](adr/ADR-008-differentiable-reconstruction-research.md) record the no-go decision for activation.

## M10 handoff

The local FastAPI service publishes the v1 workspace and inspection contract. It issues expiring capabilities, bounds uploads and artifact memory, and uses the unchanged production ingestion and detection path for preview. A synthetic four-logo PDF returned four native extraction suggestions and an authenticated PNG from the live loopback launcher. The revision API recorded split, merge, selection state, background and the actor workspace while retaining the original detections. Concurrent edits with the same revision returned one success and one revision conflict.

The independent review verified the OpenAPI request schema and sanitized responses, workspace isolation, revocation during an upload, and preservation of detector budget errors. The launcher serves machine-readable OpenAPI locally without external documentation assets. The locked suite passed 231 tests, including nine product checks. Ruff, mypy, the lock and foundation fixture checks passed. The [M10 task](../tasks/M10-product.md) tracks product acceptance.

### Processing and delivery

The M10 job API snapshots a versioned selection and uses the same isolation, reconstruction and evaluation gates as M08. The four-logo synthetic PDF produced exactly two approved standalone SVGs when two regions were enabled. A vector merge retained paint from its named origins. A bisected native outline required review while its independent sibling was approved and downloadable. An expanded opaque raster crop retained its fully enclosed foreground mask and passed quality evaluation.

The queue supports polling, cancellation and idempotency. Cancelling or deleting a queued job removes it from the bounded queue immediately. An in-flight engine stage can reach its next safe boundary. Assets are available to the owning workspace only after approval, and workspace or document removal withdraws job access. The ZIP includes the edited selection, per-region outcomes, effective configuration digests and hashes for its approved SVG files. The independent review rechecked queued cancellation, raster mask preservation and effective config digests. The locked suite passed 238 tests, including 16 product tests. A live loopback run downloaded two approved SVGs from its ZIP bundle and verified the manifest entry. The [job contract](product-api.md#processing-and-delivery-contract) records the API.

### Browser acceptance

The optional Next.js static export runs on the FastAPI loopback origin. Its editor handles uploads, page navigation, revisioned region editing, selection, per-region job outcomes, and individual or ZIP downloads. Comparison displays the original selected area beside an approved SVG, on a light, dark or checkerboard surface. The capability stays in tab memory. The optional static mount exposes the entry and generated build assets only.

Five Playwright scenarios passed in local Google Chrome using the production build. The four-logo fixture yielded two standalone SVGs for the edited selection. The first individual download matched the bundled SVG byte-for-byte. The ZIP contained the selected region IDs and both verified file hashes. A bisected candidate required review while its sibling remained approved. Another workspace was denied access to the document, job, bundle and approved SVG. A mislabeled active document was denied, and a subsequent valid upload succeeded. The independent review covered native file picking, page changes during a save, the narrow viewport, and reuse of a revoked preview URL during rapid navigation. The reviewer reran all five browser cases and verified error and recovery after an injected 503 for both the preview and SVG comparison. The frontend runtime dependency audit reported zero advisories. The local Python suite passed 239 tests including 17 product tests. TypeScript, the static build, Ruff, mypy, the lock and the foundation fixture check passed. The browser workflow and commands are in the [local product guide](product-api.md#browser-editor).

## SPEC-11 handoff

The six native worker entry points now apply their operating-system policy before loading decoder or renderer modules. The subprocess probe passed on macOS ARM64 and Linux ARM64. It verified that a worker can use its standard streams while being denied a read outside the trusted runtime, a write, execution of a child program, and loopback TCP and UDP. Linux testing used kernel 6.12.76 with Landlock ABI 6 and libseccomp 2.5.4. A kernel feature probe in the x86-64 compatibility environment returned ENOSYS for Landlock. The compatibility environment could not apply a seccomp policy. The later full-system guest run verified the x86-64 worker kernel boundary.

The Linux checks exposed a pre-existing reference-renderer startup failure. Importing the pipeline loaded the numerical evaluator and its native pools before the reference worker applied the address-space cap. Delaying those imports to construction of the processing pipeline restored approved native SVG delivery for the four-logo Linux fixture. The independent reviewer confirmed the bootstrap order and passed the sandbox, integration and API tests on macOS. The installed wheel exported an approved SVG from a synthetic transparent raster in a fresh environment. The final suite passed 246 Python tests on macOS ARM64 and 246 in an ARM64 Linux container without external networking. Five M10 Chrome scenarios passed again with the new worker policy. Ruff, mypy, the dependency lock and fixture checks passed.

Expanded quality tests cover malformed XML, scripts, events, foreign objects and external CSS and paint references. The [security guide](security.md) maps these checks to SEC-01–04. The [license inventory](adr/ADR-006-local-worker-security.md#dependency-and-artifact-terms) records the local dependency choices and distribution considerations. Runtime package advisory checks reported no known Python or npm findings at the time of this run. The subsequent complete x86-64 guest kernel test passed nine focused cases including filesystem, socket, execution and resource-limit checks. Hosted CI and deployment-specific security, resource and licensing review remain open.

## Final local acceptance

The final tree passed 260 Python tests on macOS ARM64 and 260 in an offline Linux ARM64 container. A full-system QEMU x86-64 Debian guest running Linux 6.12.118, Landlock ABI 6 and libseccomp 2.6.0 passed the nine focused security and ingestion-limit cases. That guest validates the kernel ABI used by the worker. Hosted CI and physical x86-64 performance are separate checks. The Chrome production build passed five browser scenarios. The dependency lock, fixture drift check, Ruff, mypy and TypeScript passed.

The authorized PDF generated four approved standalone SVGs. File digests matched the manifest, topology matched on all four, and the proxy visual metrics repeated the previously recorded values. A new M07 held-out run matched all 21 prior reports and case artifacts, excluding timings. All 11 reference controls met their intended status and the two simple pages matched all four logos. The two-preset comparison completed 12 paired inputs without changing the default. See the [specification acceptance matrix](local-acceptance.md) for requirement mapping and local test commands.

## Review follow-up

The tracing diagnostic now requires a regular input file and a fresh destination directory. It shares the CLI's staged publication and writes its JSON completion marker last. The original-input limit applies to submitted files. SVGs, preview rasters and inventories use their own derived-artifact caps within the existing v1 configuration. Regression checks cover the filename collision, a named pipe, a valid input whose approved SVG is larger than the input limit, and rejection of an original above that limit.

The editor validates and saves pending bounds when the user saves or processes. It announces the 64-region limit before submission and preserves the keyboard path through upload, region editing and comparison. The comparison brings the visible crop into view and preserves contrast while loading on a dark background. The editor uses Geist typography on the named type scale and Phosphor icons.

The independent reviews verified collision handling, concurrent publication and rollback, and mobile focus and selection. The complete local suite passed 264 Python tests and seven Chrome scenarios. TypeScript, the production build, Ruff, mypy, the lock and fixture drift checks passed.

## Custom PNG export

The browser editor can render an approved SVG to PNG from the comparison panel. It derives the second dimension from the asset view box, defaults the longest side to 1024 pixels, and limits both sides to 4096 pixels. Rendering uses the approved SVG with an explicit viewport and preserves its alpha channel. The existing API continues to deliver the verified SVG and ZIP artifacts. The [browser editor guide](product-api.md#browser-editor) documents the control.

The static production build and TypeScript check passed. Eight Chrome scenarios passed, including dimension validation, aspect ratio, the downloaded PNG dimensions and filename, and pixel checks for a transparent center and opaque ink. Independent review confirmed rendering and transparency in Chrome.

## Physical print export

The comparison panel exports a finished logo to an A2 or custom page after processing. It fits the approved vector proportionally inside the centered page with an optional uniform margin. PDF uses Typst 0.15.2 (Apache 2.0) for vector rendering. PNG preserves alpha, supports 150 and 300 DPI, and stores that resolution in its metadata. Both formats run through the local worker sandbox. The [editor and API guide](product-api.md#browser-editor) records the sizing and download contract.

Chrome downloaded a one-page A2 PDF with vector paths and a 4724 × 7087 PNG for a 40 × 60 cm page at 300 DPI. The test inspected the actual files for size, vector content, density, margin and transparency. Independent checks covered SVG clips and masks and executed both print formats inside the Linux ARM64 worker. The emulated x86-64 container failed the existing PDF ingestion case before reaching print export.

The static build, TypeScript, Ruff, mypy, lock and fixture checks passed. The final browser build passed eight Chrome cases. The macOS Python run passed 264 cases with one timeout in an existing raster-tracing test. Both parametrizations of that test passed on an isolated rerun. The focused API test passed with PDF and PNG downloads from the same approved asset.

## Browser editor organization

The Next.js route delegates to `frontend/features/editor`. The editor has dedicated panels, selection and polling hooks, shared HTTP access, and separate workspace, results and global stylesheets. The comparison keeps both previews side by side at 390 px and places print settings next to them on desktop. Pixel export uses a keyboard-accessible disclosure, and print export shows progress and retryable errors at the controls.

The static production build, TypeScript and all eight Chrome scenarios passed. The browser regression covers retry after a failed polling request, inline print failure followed by download, keyboard access to pixel export, and the two-column comparison at 390 px. Independent Chrome review checked the layout at 320 px and cancellation with a polling response still pending. The [editor guide](product-api.md#browser-editor) records the source layout and workflow.

## Guided editor workflow

The editor derives its current step from the document, job and approved assets. The four steps cover upload, region adjustment, processing and download. Starting a job moves focus to the processing panel. It shows the region count and offers a path back to adjustments when no assets are approved. The crop is labeled as a source-page adjustment, while the print export displays a scaled sheet with its physical dimensions and margin. Pixel sizing remains available in its own disclosure.

Nine Chrome scenarios passed, covering step transitions, focus, recovery from a job with no approved logos, and margin preview geometry. Independent review rechecked keyboard navigation at 320 × 568 px after the workflow guide was moved into normal page flow. The [editor guide](product-api.md#browser-editor) explains the new workflow.

## Processing dialog and boundary review

Active jobs report progress in a native modal with cancellation, polling retry and an option to continue in the background. Jobs with approved assets transfer focus to the result panel. A blocked result offers **Voltar aos ajustes** and selects the affected region when it can be identified. The boundary-review message is localized and explains crop and raster background recovery.

The production build, TypeScript and nine Chrome scenarios passed. The opaque PNG regression triggered boundary review with **Solicitar transparência** and made an approved SVG available for download after switching to **Manter fundo**. Browser checks also verified dismissing and reopening the processing modal and returning focus to results or adjustments. Independent review checked the engine's conditions for boundary review and informed the modal's dismissal behavior.

## Material UI

Material UI 9.6.0 and Emotion provide the editor's theme and standard buttons, panel surfaces, outlined inputs, native selects, alerts and progress indicator. The Next.js 16 App Router cache provider emits styles in the static document head. The guide and diagram overlays use their existing semantic markup, and the processing modal uses its native dialog container with MUI controls. The [editor guide](product-api.md#browser-editor) records the provider and theme locations.

The static build, TypeScript and nine Chrome scenarios passed. The browser suite checks the rendered height of numeric fields and selects after the migration. Independent Chrome review validated the static export under the existing content security policy and checked keyboard focus and layout at 320 px. The locked production npm audit reported zero known advisories.

## Visual crop and quality diagnostics

The browser editor can draw the selected region on the page preview and enable it for processing. A single raster region can also be expanded to the full page, with numeric fields available for keyboard entry. The processing dialog explains boundary review separately from failed quality evaluation.

A local JPEG of a sign reproduced both states. The automatic detection produced one disabled region in review. Full-page selection reached tracing and evaluation. Its SVG scored 94.2% visual similarity against a 95% minimum and failed topology, so it stayed in review. Tests of smaller crops and alternate tracing settings also failed topology. The source remains outside the repository.

The production build, TypeScript and ten Chrome scenarios passed. The visual crop regression checks a reverse drag, rejects an accidental short movement, and verifies that the selected bounds save through the API. The private JPEG was also verified in the browser through the full-page action and quality-review dialog.

## Automatic raster frame detection

An image-only page can use a closed inset rectangular frame as a single candidate boundary. The candidate's mask includes the enclosure and its interior artwork. A one-pixel full-width or full-height edge seam can be excluded when the frame is independently confirmed. Open frames and unrelated exterior ink fall through to ordinary grouping. The editor shows the detected frame and preserves its bounds during processing.

The private JPEG now opens in Chrome with its frame selected. The detected pixel rectangle is (14, 15)–(593, 746) in a 607 × 759 image. The exact crop reached quality evaluation and was held for review with 93.8% visual similarity and a topology failure. An independent synthetic control exported an SVG at the exact 280 × 376 frame size with SSIM and topology of 1.0. Regression cases cover the closed frame, an open frame, exterior ink, a partial-width edge line and the product crop handoff.

The full Python run passed 269 cases. The focused rerun passed all five frame cases, including the partial-width edge line added during review. The static frontend build, TypeScript and ten Chrome scenarios passed.

## Raster quality investigation

On the same private JPEG crop, default palette quantization reproduced the SVG's 93.8% SSIM. The reference-against-itself control exposed unequal contrast thresholds in proxy-mask evaluation. Two experimental mask-constrained palettes passed the existing evaluator. The best reached 98.1% SSIM, IoU 1.0 and matched all 50 components and 31 holes. Its SVG grew from 680 KB to 1.12 MB. [Measurements and proposed development target](raster-evaluation-study.md) · [Primary sources and diagnostic protocol](raster-evaluation-sources.md)

## Mask-preserving JPEG retry

The baseline pipeline runs a single mask-preserving attempt after a failed default trace for eligible opaque JPEGs. It passes the verified crop and mask to the sandboxed worker, applies up to 16 colors and evaluates the result against the original reference. Only a passing candidate can replace the baseline.

The private JPEG passed at 98.0% SSIM, foreground IoU 1.0 and matching topology. Chrome downloaded its 1,135,992-byte SVG. The same production pipeline recovered one of the four M07 JPEG controls. The synthetic integration regression covers an approved second attempt, and the selection regressions cover an approved baseline, a declined candidate, explicit tracing options and a retry timeout. [Implementation measurements](raster-evaluation-study.md#implementation-follow-up)

All 276 Python tests passed. Ruff, mypy and the uv lock check passed. Independent review validated the worker and reproduced the fallback with a separate synthetic JPEG.

## Direct access to export dimensions

Each approved result offers **Exportar com tamanho**, which opens the size settings for that region and moves keyboard focus to the print heading. The editor explains which source area is vectorized and describes the effect of the selected region background policy. Print dimensions can be changed after approval, and the same logo can be exported at several sizes without reprocessing.

The production build, TypeScript and all ten Playwright scenarios passed in Chrome. The export scenario verifies the A2 landscape preset, live custom sizing, and a 40 × 60 cm PNG with 4724 × 7087 pixels at 300 DPI. Independent Chrome verification at 320 px confirmed keyboard access to the page size selector and an immediate preview update for a custom 23 × 31 cm page.

## Mask-preserving PNG retry and sign contour experiment

An opaque PNG of the same private sign failed at 0.938484 SSIM and had 51 connected components and 32 holes against 50 and 31 in the reference. The failed trace skipped the second attempt because eligibility was restricted to JPEG. PNG now uses the same bounded retry with the original reference and mask. The worker still requires an opaque crop, and the existing approval gates are still applied. A synthetic regression covers a JPEG re-encoded as PNG without changing its decoded pixels.

The private PNG passed at 0.976990 SSIM and 1.0 foreground IoU, with all 50 components and 31 holes preserved. The API and local Chrome editor downloaded the same 1,334,232-byte SVG. All 277 Python tests passed. Independent review checked the retry, framed and transparent raster cases, and rejection of a partly transparent crop by the mask-based palette.

A separate local experiment extracted the silhouette from the closed outer frame and used it as a vector clip path. At the 579 × 731 crop size, all four corners became transparent and 415,035 interior pixels remained identical to the approved SVG. The experiment produced a local artifact. The editor still uses the rectangular crop. Product integration would need contour confidence and preview, coverage for open and ambiguous frames, and acceptance checks on the exported SVG and PNG.

## Transparent export from native PDFs

On the local `tennis.pdf`, requesting transparency correctly removed the separate full-page black paint from the candidate SVG, but evaluation held all four regions for review because the reference was unavailable. The reference worker now rasterizes the selected original PDF paint without that backdrop and maps its alpha to the evaluation grid. Approval uses the existing quality thresholds. The four regions all passed with topology 1.0 and SSIM between 0.9981 and 0.9996. Print PNG downloads included transparent pixels.

A synthetic product regression verifies transparent negative space and retained black artwork in both the SVG and print PNG. The editor shows a message beside the downloads if the current selection differs from the processing snapshot. The Chrome acceptance suite confirms that the message remains after the new settings are saved. The local Chrome editor approved all four `tennis.pdf` regions and downloaded a 1024 × 615 digital PNG with 182,729 fully transparent pixels. All 278 Python and ten browser tests passed. Independent review reproduced transparent approval for all four page rotations with and without a displaced CropBox.

## Raster frame contours and SVG with physical dimensions

The original A2 PNG for the local sign had transparent page padding and four opaque white corners within the artwork's bounding box. Confirmed raster frames now use the detected mask to recover the outer silhouette. The pipeline first requires a passing original trace, then evaluates the SVG clip against an independently rasterized clip of the original crop. The clipped output has its own SVG digest and carries contour provenance. An explicit transparency request on an opaque frame stays in review if the contour is unavailable or fails evaluation.

The print export endpoint now accepts SVG and writes the chosen page width and height in millimeters, with the same fit, centering and margin calculation as the print PNG. The editor shows the frame contour status and provides a sized SVG download alongside the original-size SVG.

Chrome downloaded both new A2 files for the local sign. The 4961 × 7016 PNG and the 420 × 594 mm SVG both rendered with four transparent corners, retained the black frame and kept the white interior opaque. The clipped asset scored 0.975961 SSIM and 0.999784 foreground IoU against the clipped reference. All 279 Python and ten Chrome tests passed. Independent review also exported the design in all three print formats with a 10 mm margin.

## Backend remodeling proposal

The proposed local backend work starts with instrumentation and per-job page preparation, then tests bounded concurrency, cancellation and repeated export reuse. A timing sample compared a four-region native PDF with a framed JPEG, including PDF and 300 DPI PNG exports at A2. The accepted v1 workspace lifecycle and native sandbox remain the starting constraints. [Proposal and baseline observations](backend-remodeling.md)

## Local 600 DPI print PNG

The print exporter accepts 600 DPI in addition to 150 and 300 DPI. A 600 DPI PNG is limited to 16,384 pixels per side, 144 million total pixels and the existing encoded byte cap. Large raster exports render overlapping strips of the approved SVG and stream RGBA rows into the PNG, with density recorded in its metadata. The 150 and 300 DPI options retain their original limits and rendering path.

The local plate exported at A2 as 9,921 × 14,031 pixels with 600 DPI and transparent corners. One run under concurrent local verification took 54.7 seconds and produced a 5,481,562-byte PNG. The stripe regression compares a transparent curve against a single render and checks positions at strip boundaries. The API regression checks 600 DPI metadata and rejects an oversized request. The Chrome test verifies that the A2 PNG option is available. The Python suite passed 280 tests and the Chrome suite passed ten. Independent review rendered the actual plate with forced stripes at 840 × 1,188 and matched the full renderer pixel for pixel. [Export contract](product-api.md#browser-editor)

## F0 handoff

- **Date:** 2026-12-11
- **Target:** F0 — Fundações ([roadmap](product/01-roadmap.md#f0-fundações-m))
- **Commit:** merge `6eb60e3` (`d570322` Task 4 module boundaries, `d90e9ac` Task 1 local compose stack and validated settings, `95e9bfc` Task 2 PostgreSQL connection pool, `5ceb3bf` Task 3 Alembic migrations)
- **Changed contracts:** `/v1` unchanged (no `/v1` routes, payloads, error codes, or existing test assertions changed). Added `compose.yaml` (`postgres:17` + `pgsty/silo:RELEASE.2026-12-07T07-00-00Z` replacing the removed `minio/minio` and `minio/mc` images), `pydantic-settings` product configuration, `psycopg_pool` connection pool without startup `CREATE TABLE`, Alembic `0001_initial_schema` with legacy `vec_*` adoption and `pg_advisory_lock(438190, 9)`, and the 7 product packages (`platform`, `identity`, `library`, `processing`, `delivery`, `storage`, `entitlements`) with AST import boundary tests (`LEGACY_ENGINE_IMPORTERS` = 17 entries).
- **Tests and actual results:**
  - `compose.yaml`: `docker compose up -d --wait postgres minio && docker compose run --rm minio-init && docker compose exec postgres pg_isready -U vectorization` exited 0 (`postgres` healthy; bucket `local/vectorization-dev` created with `pgsty/silo`); `logo-vectorize-migrate` exited 0 on two consecutive idempotent runs.
  - `VECTORIZATION_TEST_DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization uv run --locked --all-extras pytest -q`: 340 passed, 6 warnings in 125.50s (0 failed, 0 skipped).
  - `uv run --locked ruff check .`: All checks passed!
  - `uv run --locked ruff format --check src tests`: 139 files already formatted. (Note: `uv run --locked ruff format --check .` exits 1 on 2 pre-existing markdown files from `4fef8ad`: `docs/superpowers/plans/2026-12-11-f0-fundacoes.md` and `specs/SPEC-15-library-storage.md`; 231 files already formatted.)
  - `uv run --locked --all-extras mypy --strict src`: Success: no issues found in 106 source files.
  - `uv run --locked python scripts/generate_foundation_fixtures.py --check`: exit 0.
  - `npm --prefix frontend run build && npm --prefix frontend test`: Next.js build succeeded; Playwright 17 passed, 1 skipped (hosted test #16) in 59.8s.
- **Benchmark evidence:** Not run for F0.
- **Blockers:** None for F1/F4a (note: `.github/workflows/ci.yml` runs `ruff format --check .`, which hits the 2 pre-existing markdown files under ruff >=0.17).
- **ADRs:** Existing ADRs apply; none added in F0.
- **Next target:** `F1` + parallel `F4a`.

## F1 & F4a handoff

- **Date:** 2026-12-11
- **Target:** F1 — Identidade ([SPEC-13](../specs/SPEC-13-identity.md)) & F4a — Design system e app shell ([SPEC-17](../specs/SPEC-17-frontend-ux.md))
- **Commit:** F1 merge `c90803e` (`6a047bd`), contract fix `052d049`; F4a `57ea1ca`, contract/E2E alignment `01d0e70`
- **Changed contracts:** Added `/v2` identity routes (`POST /v2/auth/register`, `login`, `logout`, `logout-all`, `refresh`, `verify-email`, `forgot-password`, `reset-password`, Google OIDC+PKCE, `GET/PATCH /v2/me`), `0002_identity` migration (`users`, `oauth_accounts`, `auth_sessions`, `auth_tokens`, `auth_attempts`), cookie JWT with refresh rotation and reuse detection, CSRF/CORS/rate limiting, `AUTH_MODE=accounts`, and `ERROR_TABLE` codes (`SIGNUP_CLOSED`, `OAUTH_UNLINK_FORBIDDEN`, `OAUTH_UNAVAILABLE`, `OAUTH_ERROR`). Added F4a design tokens, app shell, SEO landing, `/entrar`, `/cadastro`, `/recuperar-senha`, `/redefinir-senha`, `/verificar-email`, and HTTP client auto-refresh.
- **Tests and actual results:**
  - `VECTORIZATION_TEST_DATABASE_URL=postgresql://vectorization:dev-only@127.0.0.1:5432/vectorization uv run --locked --all-extras pytest -q`: 357 passed, 11 warnings in 137.31s.
  - `uv run --locked ruff check .`: All checks passed.
  - `uv run --locked ruff format --check src tests`: 160 files already formatted.
  - `uv run --locked --all-extras mypy --strict src`: 124 source files, 0 issues.
  - `npm --prefix frontend run typecheck` & `build`: `tsc --noEmit` passed; 23/23 static pages built (`output: "export"`).
  - `VECTORIZATION_TEST_DATABASE_URL=... npm --prefix frontend test`: 23 passed, 1 skipped (`hosted.spec.ts` without HTTPS hosted env vars; includes real backend `auth.spec.ts`).
- **Benchmark evidence:** Not run for F1/F4a.
- **Blockers:** None for F2/F3/F4b.
- **ADRs:** Existing ADRs apply; none added.
- **Next target:** `F2` (Library, Storage, Entitlements).

## F2 handoff

- **Date:** 2026-12-11
- **Target:** F2 — Biblioteca e armazenamento ([SPEC-15](../specs/SPEC-15-library-storage.md), [SPEC-14](../specs/SPEC-14-backend-architecture.md))
- **Commit:** `376c8a5`
- **Changed contracts:** Added `BlobStore` protocol (`S3BlobStore`, `FsBlobStore`, `MemoryBlobStore`; `ENV=prod` rejects `memory`) with server-generated keys, SHA-256 verification, signed GET (`<= 60s`) and presigned PUT (`600s`). Added `0003_library_storage` migration (8 tables, zero `bytea` columns: `user_plans`, `usage_events`, `usage_counters`, `projects`, `uploads`, `documents`, `selection_revisions`, `assets`). Added `/v2/projects`, `/v2/uploads` (`/complete`), `/v2/documents`, `/v2/assets` (`/svg`, `/preview` `302` signed URLs) with cursor pagination, `404` cross-user isolation (`LIB-06`), `409 REVISION_CONFLICT` + 50-revision history, retention/purge/orphan scan (`LIB-07`/`LIB-08`), `StaticEntitlements` (`free` plan, `402 QUOTA_EXCEEDED`), `GET /v2/me/usage`, 10/hr upload rate limit, and `GET /v2/me/export` ZIP (`LCH-03`).
- **Tests and actual results:**
  - `VECTORIZATION_TEST_DATABASE_URL=...` + MinIO `pytest -q`: 371 passed, 11 warnings in 136.09s (0 failed, 0 skipped).
  - `uv run --locked ruff check .`: All checks passed.
  - `uv run --locked ruff format --check src tests`: 180 files already formatted.
  - `uv run --locked --all-extras mypy --strict src`: 141 source files, 0 issues.
- **Benchmark evidence:** Not run for F2.
- **Blockers:** None for F3.
- **ADRs:** Existing ADRs apply; none added.
- **Next target:** `F3` (Multi-user Processing & Delivery).

## F3 handoff

- **Date:** 2026-12-11
- **Target:** F3 — Processamento multiusuário e entrega ([SPEC-16](../specs/SPEC-16-processing-delivery.md), [SPEC-14](../specs/SPEC-14-backend-architecture.md))
- **Commit:** `2cc0c20`
- **Changed contracts:** Added `0004_processing_delivery` migration (`jobs`, `job_regions`, `exports_cache`, `exports`; zero `bytea` columns, `ix_jobs_claim`). Added `/v2/jobs` (`POST` `202` with `Idempotency-Key`, `GET` `ETag`/`304`, `POST /cancel`), `FOR UPDATE SKIP LOCKED` + `pg_advisory_xact_lock` + `LISTEN jobs_ready` (5s fallback), 20s heartbeat, `WORKER_LOST` crash recovery, and `run_worker_subprocess` cancellation plumbing across the 6 engine call sites without altering sandbox or engine behavior. Added `/v2/exports` (`200`/`202`), 7-day `exports_cache` keyed by `RENDERER_VERSION`, sandboxed `V2SandboxPrintRenderer`, and low-cardinality `/v2/metrics` & `/metrics` with PII scrubbing.
- **Tests and actual results:**
  - `pytest -q` (Postgres + MinIO): 379 passed in 255.87s (`0:04:15`).
  - `uv run --locked ruff check .`: passed.
  - `uv run --locked ruff format --check src tests`: 194 files already formatted.
  - `uv run --locked --all-extras mypy --strict src`: 154 source files, 0 issues.
- **Benchmark evidence:** Pytest load simulation (20 concurrent users, 4-logo PDF + job + export against 4 in-process workers): 0 HTTP 500s, 0 HTTP 429s; queue wait p50 `19.4s`, p95 `39.6s`, max `39.6s` (isolated run). Repeated A2 300 DPI PNG export cache hit p95 `< 1s`.
- **Blockers:** None for F4b.
- **ADRs:** Existing ADRs apply; none added.
- **Next target:** `F4b` (Frontend `/app/*` & `/v1` removal `BE-08`).

## F4b handoff

- **Date:** 2026-12-11
- **Target:** F4b — Editor, biblioteca `/app/*` e remoção da `/v1` ([SPEC-17](../specs/SPEC-17-frontend-ux.md), [SPEC-14 BE-08](../specs/SPEC-14-backend-architecture.md))
- **Commit:** `ec21e62` (F4b UI), `84db951` (`BE-08` `/v1` removal & `0005`), `bd51822` (CI/E2E rotation, `hosted.spec.ts` v2, bundle check)
- **Changed contracts:** Generated `/v2` OpenAPI client (`openapi-typescript`, `check:api`). Built `/app` (dropzone, sample, recent projects, `UsageMeter`), `/app/projetos`, `/app/projeto`, `/app/logos`, `/app/conta` (profile, password, Google link/unlink, sessions, LGPD export, delete account), and decomposed `/app/editor` (`editor-machine.ts`, `selection-draft.ts`, Simple/Advanced modes, async export drawer, `/mesa` -> `/app/editor` redirect). Removed `/v1` routes, legacy modules, and `vec_*` tables via `0005_drop_v1_vec_tables`; moved print helpers into `processing/` (`LEGACY_ENGINE_IMPORTERS = frozenset()`). Updated [product-api.md](product-api.md) for `/v2` and CI (`.github/workflows/ci.yml`) with `check:api` and `check:bundle`.
- **Tests and actual results:**
  - `pytest -q` (Postgres + MinIO on `bd51822`): 339 passed, 11 warnings (261.44s).
  - `uv run --locked ruff check .` & `ruff format --check src tests`: passed (167 files already formatted).
  - `uv run --locked --all-extras mypy --strict src`: passed (131 source files).
  - `uv run --locked python scripts/generate_foundation_fixtures.py --check`: passed.
  - `npm --prefix frontend run check:api && typecheck && build && check:bundle`: passed (`23/23` static pages; `/app/editor` JS gzip bundle `289.96 KB` across 24 chunks excluding `38.70 KB` polyfills, limit `<= 300.00 KB`).
  - `VECTORIZATION_TEST_DATABASE_URL=... npm --prefix frontend test`: 24 passed, 1 skipped (`hosted.spec.ts` requires `VECTORIZATION_TEST_ORIGIN`), 0 serious/critical Axe violations.
- **Benchmark evidence:** `/app/editor` JS gzip bundle `289.96 KB` excluding polyfills (`328.66 KB` total with Next.js `polyfills-*.js`).
- **Blockers:** None for code; public launch remains deferred to `F5` (`SPEC-18` hosting spike / infrastructure / deploy pipeline, `SPEC-19` PyMuPDF AGPL/Artifex license, LGPD terms/privacy, SLOs/alerts, DAST/pentest).
- **ADRs:** Existing ADRs apply; none added.
- **Next target:** `F5` (Launch readiness — deferred).

## Handoff log template
Date / target / commit / changed contracts / tests and actual results / benchmark evidence / blockers / ADRs / next target. Update after each reviewed PR; do not overwrite evidence with estimates.
