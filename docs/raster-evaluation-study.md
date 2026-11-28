# Visual quality study for a framed JPEG

## Setup

The local 607 × 759 JPEG was tested at the automatic frame crop, a 579 × 731 raster. The original decoded pixels, detected foreground mask, evaluation settings and SVG renderer were fixed. The source and intermediate artifacts were kept outside the repository. The percentage reported as visual similarity is SSIM, an index of local luminance, contrast and structure. The project separately checks foreground overlap and topology. [Measurement policy](evaluation.md#measurement-policy) · [Original SSIM paper](https://live.ece.utexas.edu/publications/2004/zwang_ssim_ieeeip2004.pdf)

## Where the score fell

The raster after the default eight-color quantization scored 0.938246. The independently rendered SVG scored the same, with the same foreground IoU and topology counts. The decoded original scored 1.0 against itself. The largest measured loss came from palette assignment before tracing. In a fixed full-crop similarity map, foreground interiors accounted for 63.7% of the loss, pixels near the foreground boundary for 30.8%, and the remaining background for 5.4%. These zones are diagnostic and do not replace the production score.

The geometry comparison also has a threshold asymmetry. Detection uses contrast greater than 26 for the proxy mask, and the evaluator infers vector foreground using greater than 16. In an identity control at 16, the original itself produced 51 connected components and 41 holes against the annotated 50 and 31. Using 26 for the identity control yielded exactly 50 and 31. The default SVG still failed topology at 26 with 51 and 32, showing a combination of real reconstruction differences and comparison asymmetry. [Detector and evaluator references](raster-evaluation-sources.md)

## Candidate comparisons

| Candidate | SSIM | Foreground IoU | Components / holes | SVG bytes | Quality decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Default, up to 8 colors | 0.938246 | 0.996473 | 51 / 32 | 680,407 | Failed |
| Up to 12 colors, ordinary assignment | 0.976666 | 0.980758 | 129 / 37 | | Failed |
| Up to 16 colors, ordinary assignment | 0.980636 | 0.980758 | 129 / 37 | | Failed |
| Up to 8 colors, mask-constrained assignment | 0.936889 | 1.000000 | 50 / 31 | 717,873 | Failed |
| Up to 12 colors, mask-constrained assignment | 0.977253 | 1.000000 | 50 / 31 | 1,089,294 | Passed |
| Up to 16 colors, mask-constrained assignment | 0.980978 | 1.000000 | 50 / 31 | 1,115,162 | Passed |

The prototype classified palette colors as foreground or background relative to the estimated white border. It assigned each original pixel to the nearest palette color within its source-mask class, traced that prepared palette with the existing sandboxed worker in pixel-contour mode, and evaluated the resulting SVG against the original crop. The production evaluator accepted the 12- and 16-color variants at the existing thresholds. The best variant preserved all 50 components and 31 holes and had CIEDE2000 p95 of 1.71. The 16-color variant increased the path count from 5,452 to 8,945 and the segment count from 35,424 to 59,680.

## Development target

Validate a single bounded, mask-constrained fallback for opaque raster inputs with a verified and aligned foreground mask. Run it only when the first candidate fails and compare it against the original reference with all production gates. Measure transfer on the independently authored M07 JPEG fixtures, preserve clean PNG controls, and report time and SVG complexity alongside scores. Keep a separate identity regression for the proxy-mask threshold asymmetry and validate any evaluator change against authored masks. The study measured one private input and did not change the production tracer or evaluator.

## Implementation follow-up

The sandboxed worker now performs the mask-constrained attempt using Pillow palette assignment. On the original private JPEG, the production pipeline approved its SVG with SSIM 0.980208, foreground IoU 1.0 and passing topology. The API and Chrome both downloaded the 1,135,992-byte SVG successfully. The production version uses Pillow for palette assignment, while the experimental measurement used a separate nearest-color calculation.

In a separate run through the production pipeline, the four M07 authored JPEG images yielded one approval from the new attempt. The held-out stepped mark passed topology and reached the existing SSIM threshold. The square ring remained in review, and the chevron and diamond ring retained their failed baseline. This comparison uses the pipeline's input-derived reference rather than the benchmark's independently authored evaluation reference. A synthetic framed JPEG regression failed at 0.9188 SSIM with the original trace and passed at 0.9536 with IoU and topology of 1.0 after the extra attempt.
