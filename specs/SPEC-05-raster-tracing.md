# SPEC-05 — Raster vectorization baseline

Target M05 | Depends on M03 | Owner tracing/ | VTracer adapter candidate.

- RAS-01: Work from original crop and explicit alpha/background policy. Convert color with documented profile handling (sRGB default when absent, with provenance). Keep a raw reference for evaluation. Use conservative denoising only when supported by evidence; do not erase narrow strokes or small accents.
- RAS-02: Estimate flat-color palette robustly (e.g., Lab clustering on interior pixels); distinguish antialias and compression colors from actual fills. Preserve color regions and topology. Gradient handling limited to supported features; otherwise warn/review. No mandatory super-resolution or generated details.
- RAS-03: VTracer adapter accepts configuration and returns candidate paths with deterministic settings where possible. Compare optional alternative parameter presets within bounded candidate budget. Preserve holes and layering; SVG only, no embedded raster in approved result.
- RAS-04: Use editable paths and independent regions; keep provenance for preprocessing, palette, algorithm version and params. Unknown or unreadable text remains traced, never replaced with guessed text.
- RAS-05: A valid SVG is not automatically approved. Send raw/reference mask and candidate to M07; fail/review when quality criteria are not met. Record performance and node count baseline for M06.

Acceptance: clean mono/multicolor logo, transparent PNG, small detached mark, thin stroke, compound holes, JPEG compression and low-resolution examples. Clean held-out flat-color target SSIM >= 0.95, foreground IoU >= 0.95, median Delta E00 <= 3 on eligible interiors. Degraded cases reported separately; no claim of recovery of information absent from input. Handoff baseline asset and metrics to M06/M08.
