# M09 difficult-layout benchmark

Run the CPU-only comparison on a new output directory per split.

```sh
uv run --locked --all-extras python -m benchmarks.m09.run --split dev --seed 97 --output outputs/m09-dev
uv run --locked --all-extras python -m benchmarks.m09.run --split held-out --seed 97 --output outputs/m09-held-out
```

Each split contains 36 original MIT-licensed 420 × 300 sheets from three identity families assigned before generating variants. Each split has six simple controls and 30 difficult cases with irregular placement, close spacing, overlap, detached taglines, severe JPEG compression, and planar and nonplanar textures. Empty planar and interior-shadow sheets test false detections. Family outlines are authored independently. Gradient direction, texture phase, noise and mark positions are deterministically perturbed. Development and held-out families share the generator and remain synthetic.

The per-case folder contains the exact input, the complete-instance masks, any experimental preview, and `case.json`. Annotations use half-open boxes in normalized page coordinates and include a complete mask even when another mark occludes it. A detached tagline is part of its parent instance. Candidate boxes in review appear separately from confirmed predictions. Only confirmed predictions enter M07 one-to-one IoU ≥ 0.75 matching. `summary.json` reports micro F1, exact count, misses, false positives, splits, merges and review pages by variant. Blank controls with no predictions have undefined F1.

## Classical comparator

The experiment estimates an RGB plane from the opaque border and creates a binary alpha preview from pixels that differ sufficiently from it. Low border span, poor plane fit, existing alpha, foreground at the edge and near-full coverage cause abstention. Both methods use the same successfully ingested page, config, source geometry, annotations, and M02 detector. The experimental path substitutes only the preview for that benchmark trial. The preview remains an artifact of the experiment.

The fixed screen asks for a hard-set gain of at least 0.05 absolute F1 with at most 0.01 loss on the simple controls. The report separates that F1 screen from regressions on empty controls. Any increase in confirmed predictions on blank pages yields `do_not_activate`. Passing the screen still calls for additional validation. Per-variant scores describe the scenarios as generated. The texture and JPEG scenarios differ in placement as well as compression. Three timed trials per page include each method's preparation and detection after shared ingestion. Peak RSS covers both methods in the runner and reports the maximum for terminated ingestion children separately. Timings represent a local CPU run. No external service or model fees were incurred.

The focus of this slice is the annotated benchmark and a classical experiment. Object detection, mask refinement, OCR ablations and differentiable reconstruction are separate experiments. Their licenses, compute cost and deployment constraints remain open.

## Boundary evidence and foreground tightening

The second round keeps the original development and held-out sheets as known regression cases. The new validation split uses three additional identity families and 51 sheets. The five added scenarios cover marks over a soft shadow, the same class of backdrop with JPEG encoding, weak ink, mixed strong and weak ink, and a blank sheet with a soft-edged cast shadow. The new families share the synthetic generator with the earlier splits.

```sh
uv run --locked --all-extras python -m benchmarks.m09.run --split held-out --seed 97 --output outputs/m09-r2-regression
uv run --locked --all-extras python -m benchmarks.m09.run --split validation --seed 97 --output outputs/m09-r2-validation
```

The four arms use the same ingested source and annotations.

| Arm | Input to M02 |
| --- | --- |
| `baseline` | Original page preview. |
| `plane` | Foreground thresholded against an RGB plane fit to the source border. This reproduces the first-round experiment. |
| `plane-edges` | The plane mask, keeping connected components with enough local contrast at their boundaries in the source RGB. |
| `plane-edges-core` | The edge-supported mask, tightened around high-contrast pixels. A component with edge support and without a high-contrast core keeps its full mask. |

If boundary filtering removes every candidate from a nonempty plane mask, the experiment falls back to the original M02 decision. It can therefore still return a review outcome on a blank shadow page. Per-variant reports include those reviews alongside false positives and misses.

The format-2 report includes `gates_by_method`. The F1 screen keeps the thresholds from round one. The recommendation also checks for additional confirmed predictions on blank pages and per-page increases in confirmed merges or splits. After validation exposed fragmentation in the tightening arm, the report added the split check. The algorithm settings and F1 thresholds were fixed before the validation run. Case reports retain the individual boxes and matches. A change in merge membership with the same count is visible at case level. The runner executes arms in a fixed order and its peak RSS covers the entire comparison.

## Transfer to a second synthetic generator

```sh
uv run --locked --all-extras python -m benchmarks.m09.run --split transfer --seed 97 --output outputs/m09-transfer
```

The transfer corpus renders nine new SVG marks with resvg in three different layouts. It includes rotated and scaled marks, a chromatic background ramp, soft shadows, subdued ink and a sharp paper swatch identified in the annotation policy as background scenery. The 36 sheets cover 270 × 170, 540 × 340 and 810 × 510 px. Two simple controls per layout use alpha and a flat opaque backdrop. The benchmark uses synthetic marks and backgrounds.

The annotations come from the rendered mark alpha at each resolution before compositing and encoding. PNG and JPEG pairs at full and half size share the same rendered pixels and annotations. Case reports include the pre-encoding raster digest, and `paired_encoding` measures the JPEG difference on those pairs. Resolution changes include a new render of the same geometry at the target size. They measure the combined effects of that grid and the detector's fixed pixel-scale features.

The transfer command compares the original preview, the first-round plane mask and the boundary-supported mask. Algorithm settings and decision thresholds match the prior round. The report includes each foreground decision and retains the per-page confirmed boxes. The sharp swatch cases test whether a foreground boundary is enough to distinguish a mark from other deliberate artwork on a page.

## Review for ambiguous attachments

In the transfer page with the paper swatch, the boundary-supported mask produced a dominant component enclosing part of the page artwork and a separate compact component. The original M02 grouping treated the compact component as an attachment. Its bounding area was about 15% of the dominant box, and the gap of 42 px was within the 61.6 px attachment range. The resulting group was confirmed.

The experimental `plane-edges-guarded` arm inspects the mask of each confirmed candidate after the boundary preview has been applied. It requests review when the group contains a separated, compact component with sufficient ink and a much larger dominant component. The settings are relative to the candidate or component dimensions and are serialized in `attachment_settings`. Flat taglines and nearby compact details have separate regression coverage. The guard preserves the original candidate ID, box and mask. Other confirmed candidates on the page remain eligible. This addresses a specific attachment pattern, and connected artwork and groups of similarly sized components can still require independent assessment.

```sh
uv run --locked --all-extras python -m benchmarks.m09.run --split transfer --seed 97 --output outputs/m09-attachment-transfer
uv run --locked --all-extras python -m benchmarks.m09.run --split validation --seed 97 --output outputs/m09-attachment-validation
```

The report lists `attachment_review_ids`, includes each review mask PNG with its raster transform, and counts `merges_sent_to_review` against the authored annotations. These are reviewed candidates. Individual confirmations still require the usual IoU match. The experiment is available in the research benchmark and the local inspection command.

## Inspect a local raster file

From the repository root, choose a PNG, JPEG or WebP and a new output directory.

```sh
uv run --locked --all-extras python -m benchmarks.m09.inspect \
  "/path/to/your-image.jpg" --output outputs/my-m09-comparison
```

Open `comparison.png` for three panels on the same source raster. The left panel uses the M02 original preview, the middle uses M09 boundary filtering, and the right adds the ambiguous-attachment protection. Green outlines mark confirmed detections and amber outlines mark candidates that require review. Numbers are local to each panel and follow its instance order in the JSON report.

`comparison.json` records each detection result, foreground decision, effective settings and artifact coordinates. `source-preview.png` contains the original ingestion preview. When the foreground experiment applies, `edge-preview.png` contains its alpha mask. Candidates that the attachment protection sends to review also have a dedicated mask PNG with a SHA-256 digest and a transform to normalized page coordinates. Reports for unannotated inputs contain detections and review counts. The annotated benchmark provides accuracy metrics.

The command uses local files and writes its report into a fresh directory. Exit code 0 indicates that the diagnostic was produced, including when detections require review. Code 2 indicates invalid or unsupported input or an existing output directory. Code 1 indicates a processing or publication error. For PDF and SVG export, use the [production CLI](pipeline.md).

## CPU model and OCR comparison

The separate M09 research environment uses the original synthetic transfer sheets and tagline controls. The classical engine keeps its existing environment. This benchmark loads only local files and verifies the pinned SHA-256 of each model and processor artifact. The optional fetch command downloads the public files independently of inference. See the [artifact source and licensing notes](m09-model-sources.md).

Reproduce the measured CPU configuration from the repository root. Use Python 3.12, Tesseract 5.5.2 and the pinned English `tessdata_fast` file. The historical dependency pins reproduce this experiment on trusted synthetic inputs. The advisory review found issues in some of these research dependencies, which remain outside the product environment.

```sh
uv venv --python 3.12 outputs/m09-model-env
uv pip install --python outputs/m09-model-env/bin/python \
  -r benchmarks/m09/model_requirements.txt -e '.[evaluation,detection,ingestion]'
uv run --locked python -m benchmarks.m09.model_artifacts outputs/m09-weights
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 \
  outputs/m09-model-env/bin/python -m benchmarks.m09.run_models outputs/m09-model-transfer-white-71 \
  --weights outputs/m09-weights --tesseract "$(command -v tesseract)" \
  --tessdata /opt/homebrew/share/tessdata --seed 71 --threads 4
```

The comparison uses 36 synthetic transfer sheets, including 6 simple controls and 6 blank negatives. M02 consumes the original image through ingestion. The detector, SAM and OCR use the equivalent RGB canvas composited over white for alpha inputs. Grounding DINO Tiny uses the fixed prompt `logo. emblem. graphic symbol.`, proposal thresholds of 0.25 and 0.15, text score 0.20 and NMS IoU 0.55. The default comparison uses a 480 px short-edge resize capped at 800 px long-edge. The fusion arm keeps the classical boxes and adds distinct 0.25-threshold proposals.

SAM ViT-B shares one image embedding per page and uses the highest model-ranked mask per prompt. Refinement can change box boundaries while preserving proposal count. Mean mask IoU for a production-like prompt arm is conditional on the original proposal matching an annotation at box IoU 0.75 or higher. The oracle arm uses annotation boxes and measures mask accuracy in isolation. It has no role in detection gates. The OCR ablations only extend an existing confirmed region when one nearby line satisfies the alignment rule and has a unique owner. They also run on 12 authored English text controls. The nearby-caption and detached-tagline cases deliberately have identical pixels and different grouping intent.

### Measured results and decision

| Arm | Hard-set F1 | Simple-set F1 | Predictions on six blank pages |
| --- | ---: | ---: | ---: |
| Classical M02 | 0.000 | 0.714 | 0 |
| Guarded classical mask | 0.435 | 0.714 | 0 |
| Grounding DINO at 0.25 | 0.921 | 1.000 | 7 |
| Grounding DINO at 0.15 | 0.843 | 1.000 | 9 |
| Guarded classical + Grounding DINO | 0.921 | 1.000 | 7 |
| Grounding DINO + SAM | 0.934 | 1.000 | 7 |
| Guarded classical + SAM | 0.435 | 0.714 | 0 |

The standard DINO arm recovered 70 of 72 hard logos. SAM refinement recovered one more and kept all seven predictions on the blank controls. Among 70 already matched DINO boxes, mean mask IoU rose from 0.474 for filled rectangles to 0.914 with SAM. The 20 matched regions with classical foreground masks averaged 0.957 IoU using those masks and 0.945 using SAM. With annotation boxes as prompts, SAM averaged 0.924 IoU on 72 hard masks. The benchmark detected no grouping gain from adding OCR to either classical arm. OCR read a supported line on each of the 12 text pages. The six pages with an aligned line had no confirmed classical proposal to extend. Giving OCR the correct symbol box recovered three intentional taglines and falsely attached the three visually identical unrelated captions.

The hard-page p95 was 4.4 ms for M02, 37.5 ms for the guarded classical arm, 793 ms for DINO and 112 ms for OCR. SAM took 1,940 ms to encode the page and 76 ms to decode the DINO prompts at p95. The runner reached 3,675 MiB peak RSS. Model files totaled 1.06 GB and execution incurred no model-service fees. The detailed report records CPU seconds per page and all gate results. The 36 white-background replay cases repeated the proposal, score and model mask observations. The 33 opaque inputs also repeated the earlier RGB conversion run. These timings are local measurements, and the three synthetic layout families limit generalization.

The deployment decision is to retain M02. Negative-control errors reject the tested DINO arms. SAM adds significant cost and reduced mean IoU when the classical foreground mask was already available. OCR added no detections. See the [machine-readable report](../benchmarks/m09/evidence/model-transfer-71.json) and [ADR-007](adr/ADR-007-advanced-detection-research.md).

## CPU differentiable reconstruction

M09 evaluated DiffVG on the M07 development identities `square-ring` and `chevron` and the held-out identities `diamond-ring` and `stepped-mark`. The only variants selected were the measured low-resolution and JPEG failures. The optimizer fits the original vector contours against the original degraded source in premultiplied RGBA. The geometry-and-color arm fits existing fill colors in addition to vertices. The topology guard tests vector ring containment and intersections, plus one-to-one raster components and holes at source resolution and twice that resolution. The evaluator uses the original high-resolution reference and mask after fitting. See [ADR-008](adr/ADR-008-differentiable-reconstruction-research.md) for the selection policy and [CPU build notes](m09-model-sources.md#verified-cpu-build-on-macos-arm64) for the local renderer.

Generate the two [M07 benchmark splits](evaluation.md) at seed 71, or reuse their unchanged case directories. Run the research benchmark with the DiffVG checkout and its extension directory on the Python path. The command uses the ARM64 macOS build paths from the source notes.

```sh
PYTHONPATH="$PWD/outputs/m09-diffvg-source:$PWD/outputs/m09-diffvg-source/build/lib.macosx-11.0-arm64-cpython-312" \
  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 \
  outputs/m09-model-env/bin/python -m benchmarks.m09.run_diffvg outputs/m09-diffvg-final-71 \
  --development outputs/m07-dev --held-out outputs/m07-held-out
```

| Case | Baseline SSIM / IoU | Geometry SSIM / IoU | Geometry and color SSIM / IoU |
| --- | ---: | ---: | ---: |
| Development square-ring, low resolution | 0.9063 / 0.9680 | 0.9688 / 0.9995 | 0.9683 / 0.9995 |
| Development chevron, low resolution | 0.9142 / 0.9448 | Original selected by source objective | Original selected by source objective |
| Held-out diamond-ring, low resolution | 0.8648 / 0.9556 | 0.9509 / 0.9517 | 0.9285 / 0.9424 |
| Held-out stepped-mark, low resolution | 0.9493 / 0.9819 | 0.9832 / 0.9958 | 0.9790 / 0.9958 |

The six fitted variants retained the original path, segment and control-point counts. Five achieved the numeric quality gates and stayed in review because the existing trace was flagged for palette review. The held-out diamond-ring geometry-and-color arm failed the numeric gates. Across all four JPEGs, both optimizers preferred the unmodified initial geometry and different paths in the originals were outside the conservative topology guard. All 16 final selection digests match the original SVGs. The independent replay reproduced the six diagnostic SVGs and their M07 reports.

The measured worker p95 was 2,070 ms for low resolution and 3,887 ms for JPEG, including process startup. Peak worker RSS was 366 MiB and the 16 trials used 139 CPU seconds with zero service fees. Keep the trial outside the default pipeline. [Per-case evidence](../benchmarks/m09/evidence/diffvg-reconstruction-71.json)
