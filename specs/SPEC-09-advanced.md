# SPEC-09 — Advanced AI and difficult-layout research

Target M09 | Depends on M08 | Optional; research before activation.

- AI-01: Build annotated hard subset (irregular layout, background textures, near/overlap, detached taglines, compression). Identify baseline failure classes and keep held-out set separate.
- AI-02: Compare classical baseline with logo object detection (YOLO/open-vocabulary Grounding DINO as candidates), SAM as mask refinement and OCR as grouping evidence. Do not assume generic segmentation understands complete brands. Benchmark each stage and ablations. Brand classification not required.
- AI-03: Evaluate DiffVG/LIVE-style differentiable optimization only for measured raster reconstruction weaknesses. Initialize from baseline geometry; constrain topology/complexity; preserve original candidate on failure. Generative hallucination is outside product scope.
- AI-04: Review model/code/weight licenses, compute costs, privacy and reproducibility. No external image transmission by default; optional feature flag, CPU baseline intact. No mandatory GPU.

Go/no-go: exploratory target +5 absolute F1 percentage points on hard set, <=1 point regression on simple set, report p95 latency/memory and cost. For reconstruction use relevant QA gates plus measurable improvement on identified failure class, not detection F1. If benefit/license/cost insufficient, document negative result instead of enabling. Handoff experiment configs, evidence, ADR and optional adapter only if approved.
