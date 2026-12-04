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

A selection region supplies `page_index`, a normalized `bbox`, a nonempty list of `origin_ids`, `enabled` and `background`. Adjustments change a box, splits use several boxes with the same origin, and merges name several origins. Each origin must be on the region's page and intersect the proposed box. Region IDs are stable for equal page, geometry and origin IDs. Background uses the core values `preserve`, `transparent` and `needs_review`. Original detections stay attached to the document. Edited selections record the actor workspace ID and revision. Initial selections enable candidates with detection status `detected`.

A region can set `confirmed` to acknowledge the suggested bounds of the sole ambiguous candidate on a raster page. The field defaults to false. Processing uses those bounds and still evaluates background handling and SVG quality. The original detection remains available for comparison.

Failures use `{"error":{"code":"…","message":"…","issue":null}}` or carry a sanitized core issue in `issue`. Invalid or unsupported source bytes return 422, exhausted resource budgets return 413, and workspace or processing capacity returns 429. The view reports the detector's candidate counts.

Start the localhost server with the locked extras.

```sh
uv run --locked --all-extras logo-vectorize-api --port 8765 --ttl-seconds 3600
```

The service publishes its request and response schemas at `/openapi.json`. Requests from a browser use the same origin. The launcher caps active connections, and the registry bounds concurrent uploads, documents and resident artifact bytes. Authentication and ordinary resource errors carry the application envelope. Server-level host and connection rejections occur before the routed operation. [FastAPI request streaming](https://fastapi.tiangolo.com/reference/request/) · [FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/)

## Backend modules

Start in [application/](../src/logo_vectorization/product/application/) to read the editor's workflows. [documents.py](../src/logo_vectorization/product/application/documents.py) reserves an upload, reads the supplied bytes, calls the inspector and publishes the result. [document_state.py](../src/logo_vectorization/product/application/document_state.py) contains the shared selection rules. [exports.py](../src/logo_vectorization/product/application/exports.py) checks access to approved assets and coordinates rendering.

Follow [ports.py](../src/logo_vectorization/product/application/ports.py) to see which operations each storage and queue implementation provides. The [application factory](../src/logo_vectorization/product/api.py) connects the [HTTP routes](../src/logo_vectorization/product/http/) to the in-memory [document registry](../src/logo_vectorization/product/state.py) and [job queue](../src/logo_vectorization/product/jobs.py), or to their [PostgreSQL equivalents](../src/logo_vectorization/product/database/). HTTP routes handle authentication credentials, request parsing, status codes and response headers.

Both queues share [job_model.py](../src/logo_vectorization/product/job_model.py) for submission rules, region processing and result publication. The [production worker](../src/logo_vectorization/product/worker.py) consumes PostgreSQL jobs independently of HTTP requests. The [document inspector](../src/logo_vectorization/product/inspection.py) and [region processor](../src/logo_vectorization/product/selected.py) connect the editor to the vectorization engine.

## Browser editor

From the repository root, use Node.js 24+, npm and uv.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked --all-extras logo-vectorize-api --editor frontend/out
```

Open [the local editor](http://127.0.0.1:8765). Choose a PDF, PNG, JPEG or WebP. Select a page and a region, edit its bounds as percentages of the page or split or merge regions, and set its background policy. Review the checkboxes for the regions to process. The editor validates and saves typed bounds and selection changes before queuing a job. A job accepts up to 64 selected regions. Compare an approved SVG with the original selected area, switch the preview background, or download the SVG or ZIP with its manifest. Review and failed regions appear in the job status. Remove the previous result to start another job on the same document.

The editor shows four steps: **Enviar**, **Ajustar**, **Vetorizar** and **Baixar**. The crop settings in **Ajustar** define which area of the source page is vectorized. Export dimensions are configured in **Baixar**. A processing dialog shows the number of processed regions, offers cancellation, and can be reopened with **Ver processamento** after dismissing it. When approved logos are available, the dialog closes and each approved result offers **Exportar com tamanho**. A result without an approved logo stays in the dialog and offers **Voltar aos ajustes**, selecting the region that needs attention when available.

**Fundo da região** controls how the source background is handled during vectorization. **Manter fundo** keeps the background that is part of the region. **Solicitar transparência** requires a background the engine can reliably separate or existing source transparency. **Revisar fundo** holds the region for review. **Fundo da prévia** applies to the comparison display.

For a native PDF, **Solicitar transparência** can omit a confirmed separate page backdrop while preserving the artwork, including black shapes belonging to the logo. The approved SVG and its PNG exports retain transparent areas. Apply the policy to each relevant region before processing.

When processing yields an approved logo, the editor opens a dedicated results screen with the first approved logo selected and its export controls visible. Use **Voltar aos ajustes** to return to the source and selection, then **Ver resultados** to reopen the current job. The results screen identifies downloads from the previous run after selection changes. Use **Remover resultado**, then **Processar seleção**, to apply the new settings.

**Os limites do logo precisam de revisão** indicates an unresolved boundary or a requested background removal the engine could not verify. Check that the crop includes the complete logo and excludes unrelated elements. For raster images with an incorporated background, try **Manter fundo** or use a PNG with existing transparency.

Select a region and choose **Desenhar recorte** to mark it directly on the page preview. Drag from one corner to the opposite corner. The edited region is enabled for processing, and **Salvar seleção** or **Processar seleção** saves its bounds. The numeric boundary controls provide the same adjustment using the keyboard. For a raster page with a single region, **Usar imagem inteira** can select the full source image. The processing dialog distinguishes boundary review from quality review and shows relevant similarity or geometry measurements when they are available.

If the only detected region on an image is in review and its suggested bounds contain the entire logo, choose **Confirmar recorte** to select it without changing its bounds.

If the detector identifies a closed outer frame, the preview reports **Moldura externa detectada** and selects the framed content automatically. The tracing pipeline can clip approved artwork to the detected outer contour, preserving the frame and its interior. When the clipped output passes evaluation, the export panel reports **Recorte pela moldura aplicado**. The transparent corners are carried into the original-size SVG and the sized exports. **Solicitar transparência** on an opaque framed region requires a passing contour clip, and an ambiguous result stays in review.

For each approved logo, **Adicionar contorno?** offers **Sem contorno**, **Branco**, and **Preto**. The choice applies to the comparison, the print preview, and individual downloads during the current editor session. Its width is 2% of the shorter side of the original SVG viewport. The outline follows the exterior of the visible artwork and leaves enclosed transparent areas intact. The full outlined logo fits inside the print margins. The ZIP still contains the original approved SVGs and manifest.

Use **Tamanho do PDF em lote** to select A0 through A6 in portrait or landscape, or enter custom dimensions from 1 to 200 cm. **Baixar tudo em PDF** creates one page per approved logo in selection order. Every page uses the selected size. The default is portrait A4. The logo is centered and scaled proportionally with a margin of up to 10 mm per side. For very small pages, the margin is capped at one tenth of the shorter side, rounded down to whole millimeters.

Choose **Exportar com tamanho** for an approved logo. In **Tamanho da página**, select A0 through A6 in portrait or landscape, or choose **Personalizado** to enter page dimensions from 1 to 200 cm, in increments of 0.1 cm. Select **Salvar como padrão** to reuse that paper size in later exports and sessions in the same browser. Switching sizes without saving applies only to the current export panel. The logo is centered and scaled proportionally to fit inside the page. A single optional margin applies on all four sides and defaults to zero. **Baixar PDF vetorial** creates a PDF with the selected page size. **Baixar SVG com tamanho** creates a vector SVG with intrinsic width and height in millimeters and the same proportional placement. **Baixar PNG para impressão** creates a PNG with a transparent canvas and 150, 300 (default) or 600 DPI, recorded in its density metadata. A2 at 600 DPI exports as 9921 × 14031 px. The 150 and 300 DPI options keep the 8192 px side and 40 million pixel limits. At 600 DPI the limits are 16,384 px per side and 144 million pixels. You can download the same approved logo at another size without processing it again.

The high-resolution PNG samples the approved vector more densely. The geometry and detail available from the source are already determined at vectorization time. For printing the approved paths directly, use the sized PDF or SVG.

The print preview shows the approved logo within a scaled sheet and marks the margin on each edge. Changing the page size or margin updates this preview immediately.

For a PNG sized directly in pixels, expand **PNG em pixels**, enter **Largura em px** or **Altura em px**, and select **Baixar PNG**. The editor calculates the other side from the displayed SVG's aspect ratio, including its outline when selected, and rounds to whole pixels. Both sides must be between 1 and 4096 px. The default is 1024 px on the longest side. The browser renders this PNG at the chosen size and preserves its transparency independently of the preview background.

The editor holds its bearer token in the current tab's memory. Reloading the tab starts a new session. Use **Encerrar sessão** to explicitly delete the workspace. The service also expires workspaces and clears them when the process restarts. The export's entry page and Next build assets are served by FastAPI on the same loopback origin. Uploads and artifacts remain behind the authenticated API.

Run the acceptance suite after building the frontend. Playwright launches its own local service on port 8766 and generates a synthetic PDF.

```sh
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend test
```

To use an installed Google Chrome, run `PLAYWRIGHT_CHANNEL=chrome npm --prefix frontend test`. See the [M10 task](../tasks/M10-product.md) for requirement coverage.

The Next.js route and global styles live in `frontend/app`. Editor panels, selection state, job polling and editor styles live in `frontend/features/editor`. Its `export` folder contains the print and pixel export controls, and `frontend/lib/api.ts` defines the local HTTP client and browser-facing contracts.

The editor uses Material UI 9.6.0 with Emotion. `frontend/app/material-provider.tsx` installs the Next.js App Router cache provider, and `frontend/app/theme.ts` defines the Geist typography, palette and reusable component styles. Use MUI for standard buttons, surfaces, form controls, alerts and progress. The processing overlay uses the browser's native dialog for focus and keyboard behavior, with MUI controls inside. [MUI App Router integration](https://mui.com/material-ui/integrations/nextjs/)

## Processing and delivery contract

| Operation | Request and response |
| --- | --- |
| `POST /v1/documents/{id}/jobs` | Takes JSON `{"selection_revision":0}` and an `Idempotency-Key` header. Returns 202 with the new or previously accepted job. |
| `GET /v1/jobs/{id}` | Reports `queued`, `running`, `completed`, `partial`, `failed` or `cancelled`. Includes completed-region outcomes and total/finished counts. |
| `POST /v1/jobs/{id}/cancel` | Cancels a queued or running job. A running engine stage can reach its next safe boundary. |
| `DELETE /v1/jobs/{id}` | Removes job metadata and downloadable artifacts. |
| `GET /v1/jobs/{id}/assets/{region_id}` | Downloads a standalone SVG when the job is completed or partial. Optional query parameter `outline` accepts `none` (default), `white`, or `black`. The default returns the verified approved bytes. |
| `POST /v1/jobs/{id}/assets/{region_id}/print` | Takes JSON with integer `width_mm` and `height_mm` from 10 to 2000, optional `margin_mm` (default 0), `format` (`pdf`, `png`, or `svg`), optional `dpi` (150, 300, or 600, default 300), and optional `outline` (`none`, `white`, or `black`, default `none`). Returns a single-page attachment derived from the owning workspace's approved SVG. |
| `GET /v1/jobs/{id}/bundle` | Downloads a ZIP containing approved SVG files and `manifest.json`. |
| `GET /v1/jobs/{id}/pdf` | Downloads the approved SVGs as a single PDF with one page per logo. Optional query parameters `width_mm` and `height_mm` must be supplied together as integers from 10 to 2000. Both default to A4 dimensions (210 × 297 mm). Available through `pdf_url` on deliverable jobs with approved assets. |

A job captures the authorized selection revision, origins and background policy before queuing. Enabling a region leaves the existing engine gates in force. Native edits that bisect a paint operation require review. Raster edits rebuild the source crop. A single fully contained foreground mask stays in its original affine frame. An opaque crop with insufficient foreground evidence can require review. A repeated idempotency key refers to the same captured request while that job exists. Changing its revision returns 409. Document deletion or workspace expiry withdraws job and artifact access.

The local worker processes one job at a time and bounds both active requests and retained outputs. It preserves per-region failures and delivers successful regions in a partial job. Cancellation withholds downloadable results. The bundle manifest includes the selection provenance, source and base configuration digests, region outcomes with effective configuration digests and approved file digests. Download names are generated from server IDs.

Outline generation and physical export share one bounded sandboxed render slot. The worker validates the SVG subset, passes the SVG as data to the [Typst PDF renderer](https://pypi.org/project/typst/0.15.2/), and uses resvg and Pillow for PNG. The routes recheck asset access before returning derived files. Outline or print requests return `409 CAPACITY` when that slot is occupied. An invalid style or repeated `outline` query value returns `422 INVALID_REQUEST`. An explicit generation limit returns `422 LIMIT_EXCEEDED`, and an outline failure or timeout returns `503 OUTLINE_FAILED`. Generation uses a silhouette sampled at up to 2048 points on the longest side. Extremely elongated artwork can fall below the minimum sampling resolution and remains available in its approved form. Outlined attachments include `-contorno-branco` or `-contorno-preto` before the extension.
