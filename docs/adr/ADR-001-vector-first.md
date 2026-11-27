# ADR-001 — Vector-first processing
Status: proposed for integrator ratification.
Context: PDF sample contains native drawing records and no reported raster images. Retracing can discard geometry and create unnecessary nodes.
Decision: inspect source, preserve native geometry when supported, render only for detection/evaluation; raster trace only raster content; hybrid preservation or review.
Alternatives: rasterize everything (simpler, potential fidelity loss); native-only (cannot support PNG/JPEG).
Consequences: need parser feature inventory, coordinate and compositing fidelity, fallback/review and licensing evaluation. Validate with M04/M07/M08; revisit unsupported feature rate.
