# Local product API v1

The M10 prototype uses an opaque bearer capability per workspace. Call `POST /v1/workspaces` and keep the returned token in the client session. Send it as `Authorization: Bearer <token>` on all workspace and document calls. The API is served on loopback. An expired token returns 401. Unknown and foreign document IDs both return 404.

| Operation | Request and response |
| --- | --- |
| `POST /v1/workspaces` | Issues a workspace ID, bearer token and expiry duration. |
| `DELETE /v1/workspace` | Revokes the capability and deletes its documents. |
| `POST /v1/documents` | Streams an `application/octet-stream` body. Magic-byte validation and source inspection return a document view or a typed error. |
| `GET /v1/documents/{id}` | Returns source format, ordered pages, strategy suggestions, original detection outcomes and the current selection. |
| `GET /v1/documents/{id}/pages/{index}/preview` | Returns the authenticated ingestion PNG. |
| `PUT /v1/documents/{id}/selection` | Takes `expected_revision` and `regions`. An outdated revision returns 409. Successful changes increment the revision. |
| `DELETE /v1/documents/{id}` | Removes the document and its selection from the workspace. |

A selection region supplies `page_index`, a normalized `bbox`, a nonempty list of `origin_ids`, `enabled` and `background`. Adjustments change a box, splits use several boxes with the same origin, and merges name several origins. Each origin must be on the region's page and intersect the proposed box. Region IDs are stable for equal page, geometry and origin IDs. Background uses the core values `preserve`, `transparent` and `needs_review`. Original detections stay attached to the document. Edited selections record the actor workspace ID and revision. Initial selections enable confirmed candidates.

Failures use `{"error":{"code":"…","message":"…","issue":null}}` or carry a sanitized core issue in `issue`. Invalid or unsupported source bytes return 422, exhausted resource budgets return 413, and workspace or processing capacity returns 429. The view reports the detector's candidate counts.

Start the localhost server with the locked extras.

```sh
uv run --locked --all-extras logo-vectorize-api --port 8765 --ttl-seconds 3600
```

The service publishes its request and response schemas at `/openapi.json`. Requests from a browser use the same origin. The launcher caps active connections, and the registry bounds concurrent uploads, documents and resident artifact bytes. Authentication and ordinary resource errors carry the application envelope. Server-level host and connection rejections occur before the routed operation. [FastAPI request streaming](https://fastapi.tiangolo.com/reference/request/) · [FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/)

## Browser editor

From the repository root, use Node.js 24+, npm and uv.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked --all-extras logo-vectorize-api --editor frontend/out
```

Open [the local editor](http://127.0.0.1:8765). Choose a PDF, PNG, JPEG or WebP. Select a page and a region, edit its bounds as percentages of the page or split or merge regions, and set its background policy. Review the checkboxes for the regions to process. The editor validates and saves typed bounds and selection changes before queuing a job. A job accepts up to 64 selected regions. Compare an approved SVG with the original selected area, switch the preview background, or download the SVG or ZIP with its manifest. Review and failed regions appear in the job status. Remove the previous result to start another job on the same document.

The editor holds its bearer token in the current tab's memory. Reloading the tab starts a new session. Use **Encerrar sessão** to explicitly delete the workspace. The service also expires workspaces and clears them when the process restarts. The export's entry page and Next build assets are served by FastAPI on the same loopback origin. Uploads and artifacts remain behind the authenticated API.

Run the acceptance suite after building the frontend. Playwright launches its own local service on port 8766 and generates a synthetic PDF.

```sh
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend test
```

To use an installed Google Chrome, run `PLAYWRIGHT_CHANNEL=chrome npm --prefix frontend test`. See the [M10 task](../tasks/M10-product.md) for requirement coverage.

## Processing and delivery contract

| Operation | Request and response |
| --- | --- |
| `POST /v1/documents/{id}/jobs` | Takes JSON `{"selection_revision":0}` and an `Idempotency-Key` header. Returns 202 with the new or previously accepted job. |
| `GET /v1/jobs/{id}` | Reports `queued`, `running`, `completed`, `partial`, `failed` or `cancelled`. Includes completed-region outcomes and total/finished counts. |
| `POST /v1/jobs/{id}/cancel` | Cancels a queued or running job. A running engine stage can reach its next safe boundary. |
| `DELETE /v1/jobs/{id}` | Removes job metadata and downloadable artifacts. |
| `GET /v1/jobs/{id}/assets/{region_id}` | Downloads a verified, approved standalone SVG when the job is completed or partial. |
| `GET /v1/jobs/{id}/bundle` | Downloads a ZIP containing approved SVG files and `manifest.json`. |

A job captures the authorized selection revision, origins and background policy before queuing. Enabling a region leaves the existing engine gates in force. Native edits that bisect a paint operation require review. Raster edits rebuild the source crop. A single fully contained foreground mask stays in its original affine frame. An opaque crop with insufficient foreground evidence can require review. A repeated idempotency key refers to the same captured request while that job exists. Changing its revision returns 409. Document deletion or workspace expiry withdraws job and artifact access.

The local worker processes one job at a time and bounds both active requests and retained outputs. It preserves per-region failures and delivers successful regions in a partial job. Cancellation withholds downloadable results. The bundle manifest includes the selection provenance, source and base configuration digests, region outcomes with effective configuration digests and approved file digests. Download names are generated from server IDs.
