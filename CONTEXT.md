# Project context — Logo Vectorization Engine

Status: specification, not implementation. This package complements the initial README, AGENTS.md and tasks/M00–M10. Do not replace existing code or approved contracts. The integrator must reconcile any divergences before implementation.

## Origin and problem
The Logo Vectorization Engine identifies an unknown number of logo instances in raster, vector or hybrid documents, isolates each complete visual identity, and exports each approved instance as an independent, editable SVG. Each instance includes the visual relationships between its symbol, lettering, tagline and any intentional background. In early development, visual and geometric fidelity and editability take priority over processing speed. Reduce unnecessary path complexity where quality measurements support it.

The project began as a brainstorm for high-fidelity logo vectorization. Converting a raster into an SVG is insufficient: professional output must retain identity, geometry, color, typography, negative space and editability. The product targets logos rather than arbitrary photographs. Candidate techniques discussed: Potrace (binary tracing), VTracer (multicolor baseline), computational geometry, DiffVG and LIVE (experimental optimization). No performance superiority has been benchmarked.

The user supplied `tennis.pdf`, which shows four separate marks on a shared black background. The original PyMuPDF inspection returned one page (17007.873 × 4251.968 PDF points), rotation 0, 252 drawing records, no displayed raster images reported by `get_image_info()` and no extractable text. The four visual annotations are Squash Tennis Shop, Squash Tennis Center, Davi Barros Tennis and Um Saque para a Vida. Preliminary spatial grouping associated 251 records with the four marks and one with the background. These parser observations and grouping results require independent reproduction. Native extraction still needs validation through four standalone SVG exports. See specs/SPEC-02-detection.md and specs/SPEC-04-native-extraction.md for acceptance.

## Architecture direction
Vector-first; analyze each page, detect and group instances, isolate and route each logo by local content, extract native vectors when supported, trace raster otherwise, evaluate each candidate, then export independent SVGs and a manifest. Hybrid content must not silently become raster-only. The processing unit is a logo instance, not a document. CPU/local CLI first; cloud, web UI, GPU and semantic AI follow a measured baseline.

## Decisions and open questions
User requirements: high-detail quality and multi-logo detection. Proposed engineering decisions: Python 3.12, adapters, VTracer, independent evaluation and M00–M10 stage gates. See docs/adr for proposed decisions, not ratified contracts. No repository state or Codex implementation progress was inspected for this package. Do not assume M00 has started or completed merely because its initialization prompt was sent.

## Start here
1. README.md and AGENTS.md (existing repository files).
2. specs/README.md, SPEC-00-foundation.md and SPEC-01-product.md.
3. The task assigned to you and its linked spec in the index.
4. docs/PROJECT_STATE.md and applicable ADRs.

The original client PDF is not included. Authorized users may place it at datasets/private/tennis.pdf. No source content or model weights should be committed without clearance.
