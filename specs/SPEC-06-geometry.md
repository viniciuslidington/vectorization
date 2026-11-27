# SPEC-06 — Geometric reconstruction and typography

Target M06 | Depends on M05 | Post-baseline improvement, not MVP blocker | Owner geometry/.

- GEO-01: Fit candidate line, circle, ellipse, polygon or cubic Bézier to a contour using least squares/robust fitting as appropriate. Use corner-aware segmentation and preserve intended discontinuities; optional RANSAC for outliers. Ramer–Douglas–Peucker may propose simplification, not mandatory final curve representation.
- GEO-02: Compare candidate to baseline using contour distance, fill error and topology checks. Keep original if fit exceeds tolerance, introduces self-intersection, loses holes or changes overlap. Prefer few primitives only after quality constraints. Do not enforce perfect symmetry without evidence; intentional asymmetry matters.
- GEO-03: Use normalized tolerances or scale-dependent pixel tolerances. Maintain joins/continuity where warranted. Record per-path decisions and reversible mapping. Boolean ops must preserve fill rules and topology.
- GEO-04: Typography outlines are authoritative. OCR/font recognition can provide hints for grouping or research; no automatic font substitution or fabricated glyphs. Any font-based reconstruction requires high-confidence shape match and authorized font; otherwise keep outlines.

Objective proposal: minimize geometric/raster error plus a node-complexity penalty, subject to no critical topology regression. Calibrate weights on development set; do not trade away fidelity for average score. DiffVG optimization belongs to M09 research unless separately authorized.

Acceptance: >= 20% aggregate reduction in defined geometric subset versus M05 baseline (node counting fixed by M07), while retaining baseline quality gates and no material regressions; report per-case results and rejected candidates. Fixtures include arcs, corners, thin strokes, holes, irregular contours and typography. If gain cannot be demonstrated, preserve baseline and document no-go. Handoff optional refiner to M08.
