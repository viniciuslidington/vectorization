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

Open [the local landing page](http://127.0.0.1:3000) and choose **Acessar a mesa** (override ports with `DEV_PORT`, `NEXT_PORT`, or `API_PORT`).

To run the backend and frontend in separate terminals, start FastAPI first from the repository root.

```sh
uv run --locked --all-extras logo-vectorize-api --port 8765
```

In the second terminal, run the frontend and its local proxy.

```sh
npm --prefix frontend run dev -- --frontend-only
```

Use the same [local editor URL](http://127.0.0.1:3000/mesa). If FastAPI uses another port, set `API_PORT` in the frontend terminal.

To run with local PostgreSQL (and MinIO) via Docker Compose:

```sh
docker compose up -d --wait
cp .env.example .env.local
npm --prefix frontend run dev:neon
```

The launcher reads `DATABASE_URL` from the repository root’s ignored `.env.local`, runs database migrations before starting FastAPI, and serves the editor at [the local editor URL](http://127.0.0.1:3000/mesa). To use a Neon development branch instead, link the Vercel project and run `vercel env pull .env.local --environment development` from the root first. The standard `dev` command uses in-memory storage.

To build and serve the static export directly from FastAPI:

```sh
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked --all-extras logo-vectorize-api --editor frontend/out
```

Open [the local editor](http://127.0.0.1:8765/mesa). Upload a PDF or image, select the regions to process, and download the approved logos as SVG, PNG, or a vector PDF sized for printing. Choose A2 or enter custom page dimensions in centimeters after processing the logo. The [local product guide](docs/product-api.md) explains preview, selection editing, and the local test commands.

## Host the private editor

Deploy the static Next.js frontend and FastAPI together on Vercel from the repository root. The [Vercel hosting guide](docs/hosting.md#deploy-the-frontend-and-fastapi-to-vercel) covers PostgreSQL, environment variables, background processing, and deployment verification. The same guide includes the single-container Docker setup.
