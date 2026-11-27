# vectorization
Vectorization for images

See the [Logo Vectorization Engine project assessment](docs/project-assessment.md) for the repository baseline, proposed module boundaries, and recommended first milestone.

The [M00 foundation guide](docs/foundation/contracts-v1.md) describes the shared contracts, local checks, and handoff examples.

The [M01 ingestion guide](docs/ingestion.md) shows how to inspect PDF, PNG, JPEG and WebP documents locally.

The [M02 detection guide](docs/detection.md) shows how to inspect logo groups, review candidates and raster masks.

The [M03 isolation guide](docs/isolation.md) shows the crop, source selection and strategy chosen for each instance.

The [M04 extraction guide](docs/extraction.md) shows how to export and compare standalone editable SVG candidates.

The [M05 raster tracing guide](docs/tracing.md) shows how to trace an isolated raster logo and compare it with its original crop.

The [M06 geometry guide](docs/geometry.md) shows how to compare an optional polygon refinement with the original trace.

The [M07 evaluation guide](docs/evaluation.md) shows how to run the synthetic benchmark and inspect per-candidate quality gates.

The [M08 pipeline guide](docs/pipeline.md) shows how to inspect documents and export approved SVGs with the `logo-vectorize` CLI.

The [M09 difficult-layout guide](docs/difficult-layouts.md) shows how to reproduce the hard-layout benchmark and compare the experimental detector on a local raster file.

The [local acceptance evidence](docs/local-acceptance.md) maps the implemented features and benchmark results to the specifications.

The [local security guide](docs/security.md) lists supported worker hosts, the sandbox check and dependency terms.

## Run the local editor

From the repository root, build the browser editor with Node.js 24+ and npm. The engine and API continue to use the Python environment managed by uv.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked --all-extras logo-vectorize-api --editor frontend/out
```

Open [the local editor](http://127.0.0.1:8765). Upload a PDF or image, select the regions to process, and download the approved SVGs. The [M10 local product guide](docs/product-api.md) explains preview, selection editing, and the local test commands.
