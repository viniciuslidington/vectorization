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

For hot-reload development without building the static export, start both the Next.js dev server and the FastAPI backend behind a same-origin local proxy:

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open [the dev editor](http://127.0.0.1:3000) and sign in with `admin` / `admin`. The dev launcher uses this account when no other access settings are provided. Override ports with `DEV_PORT`, `NEXT_PORT`, or `API_PORT`.

To build and serve the static export directly from FastAPI:

```sh
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked --all-extras logo-vectorize-api --editor frontend/out
```

Open [the local editor](http://127.0.0.1:8765). Upload a PDF or image, select the regions to process, and download approved logos in SVG, PDF, PNG, TIFF or lossless WebP. Choose A2 or enter custom page dimensions in centimeters after processing the logo. The [local product guide](docs/product-api.md) explains preview, selection editing, and the local test commands.

## Run the editor with private access

Set `VECTORIZATION_EMAIL` and `VECTORIZATION_PASSWORD` in the server environment for the initial private account. Use a unique password of at least 16 bytes. These settings also enable sign-in for a local preview. The standalone loopback server runs without sign-in by default. Set `VECTORIZATION_DEV_LOGIN=1` to try the same test account with the static build.

For a hosted editor, also set `VECTORIZATION_PUBLIC_ORIGIN` to the public HTTPS origin, for example `https://editor.example.com`. Serve FastAPI and the static build on that same origin through an HTTPS reverse proxy that preserves the public `Host` header. Keep the FastAPI listener private behind the proxy. A network listener started with `--host 0.0.0.0` requires all three settings.

Use one backend process. Login sessions, uploaded files, and jobs are held in memory and end on restart. Signing out invalidates the session and releases its workspaces.
