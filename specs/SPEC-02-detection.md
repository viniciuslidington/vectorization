# SPEC-02 — Multi-logo instance detection

Target M02 | Depends on M01 | Owner detection/ | Output DetectionResult to M03/M07.

## Requirements
- DET-01: Infer count and boundaries without user-supplied count, brand names or tennis-specific thresholds. Return zero on genuinely empty supported pages.
- DET-02: Group disconnected glyphs, symbols and taglines; distinguish multiple close identities. Exclude page-wide backdrop as an instance when justified, without excluding intentional dark shapes.
- DET-03: Deterministic order page index then reading-order rows (top-to-bottom, within row left-to-right); define row overlap/tie rule in M00. Emit bbox, component references, method, heuristic score or null, and warnings.
- DET-04: When separation is ambiguous, return candidate group(s) with needs_review and evidence, not confident fabricated counts. Preserve unresolved components and avoid double assignment except explicitly shared composition dependencies.

## Baseline algorithm proposal
1. For vector pages use native painted component extents including stroke and clip effects; for raster use foreground mask and connected components with alpha-aware color/background estimation. Keep original input unchanged.
2. Identify whitespace cuts using x/y occupancy projections and adaptive gaps; recurse only when split is supported by whitespace and relative group dimensions. Use both horizontal and vertical layouts. Do not assume equal cells.
3. Build candidate graph on remaining components. Edge features: normalized inter-box gap, alignment, vertical/horizontal overlap, local relative scale and intervening whitespace. Optional color/typographic evidence is secondary, since logos may use multiple colors. Cluster with bounded deterministic rules; avoid transitive chaining across separate logos (check group extent and whitespace barriers). DBSCAN is an experiment, not mandatory.
4. Generate competing split/merge hypotheses where scores are close; use explicit review state. Preserve original component IDs for native extraction. For raster, carry region/mask references, not only crop coordinates.

Config knobs: foreground tolerance, min component area (with fine-detail exception), relative gap threshold, graph weights, ambiguity margin; all versioned and calibrated on dev set. No fixed pixel threshold across resolutions.

## Acceptance matrix
| Case | Expected |
|---|---|
| Blank | 0 |
| One mark with detached tagline | 1 |
| Two distinct marks with similar colors | 2 |
| Four separated marks horizontally | 4, L→R |
| Vertical/grid layouts, 5+ marks | Correct count/order |
| Near/overlap ambiguity | Review or correct assignment; no silent merge |
| Same logo repeated | Separate occurrences |
| Shared dark background | Not a fifth mark; intentional black retained |

Baseline F1 >= 0.90 on simple held-out annotated layouts using one-to-one bbox IoU >= 0.75; report exact count accuracy, merges and splits independently (SPEC-07). Include scale and layout perturbations. Private `tennis.pdf`: four complete instances in visual order (Squash Tennis Shop, Squash Tennis Center, Davi Barros Tennis, Um Saque para a Vida); no background instance, no clipped glyphs. Names are annotation labels only. Use authorized private data and record pending if unavailable. Synthetic equivalent is mandatory for CI but does not replace private-case acceptance.
