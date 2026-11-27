# M04 Native Vector Extraction

M04 accepts v1 `IsolatedLogo` inputs routed to `native_extraction`. It returns a v1 `VectorAsset` with a standalone SVG candidate, local viewBox, source paint IDs and engine provenance. Quality approval belongs to M07/M08.

## Export and inspect

```sh
uv sync --locked --extra ingestion --extra detection --extra isolation --extra extraction
uv run --locked --extra ingestion --extra detection --extra isolation --extra extraction \
  python scripts/inspect_extraction.py input.pdf outputs/extraction --verify
```

The diagnostic saves SVGs, an extraction report, and, with `--verify`, PNG renderings of the SVG and unchanged source PDF region. `--background transparent` follows M03's policy for removing a separately identified vector backdrop. An intentionally changed backdrop has no PDF-region score in this diagnostic. Keep private inputs and generated outputs local.

```python
from logo_vectorization.extraction import NativePdfExtractor

asset = NativePdfExtractor(store).extract_vector(isolated_logo, config)
svg_bytes = store.resolve(asset.svg)
```

Use the artifact store shared by ingestion and isolation. An unsupported native feature yields a scoped `StageError` that the orchestrator can surface for review. Failed candidates are not published.

## Feature support

| PDF feature | M04 behavior |
| --- | --- |
| Lines, curves, closed and compound paths, fill rules, strokes, dashes, caps and joins | Forward the original path paint and graphics state in source order. A combined fill and stroke forwards both operations. |
| Rotation, page crop, nested Form transforms and nonuniform stroke transforms | Apply the displayed page-to-local transform while preserving the source paint matrices. Clip the standalone SVG to its local viewport. |
| Native path clips, opacity and ordinary source-over groups | Keep required clip dependencies and path opacity. Unsupported group compositing cannot produce a confirmed native candidate. |
| Existing glyph outlines and embedded text | Existing vector paths remain paths. Live text requires an explicitly authorized embedded font SHA-256 and matching runtime font bytes. Set comma-separated digests with `options.extraction.authorized_font_sha256`. Missing, substitute, unapproved and Type 3 fonts require review. |
| Shared vector backdrop | Honor the M03 selection. Preserve the shape under the viewport or omit the separately selected backdrop when requested. |
| Images, shadings, pattern tiles, unsupported blends and image masks | Reject selected unsupported paint or composition with a typed failure. Unselected paint is skipped. |

The worker checks that engine events match M01's paint sequence and forwards only selected events and required graphics state. The SVG allowlist rejects scripts, raster image elements, external links, stylesheets and other unsupported markup. Native glyph references and clipping can use local IDs. The source file remains immutable. The existing local subprocess restrictions and budget limits apply.

PyMuPDF 1.28.2 supplies access to the PDF and SVG devices under the terms in [ADR-004](adr/ADR-004-ingestion-adapters.md). The independent comparison uses the MIT-licensed `resvg-py` 0.5.0 as a development dependency. [PyMuPDF SVG documentation](https://pymupdf.readthedocs.io/en/latest/page.html#Page.get_svg_image) · [resvg-py license](https://resvg-py.readthedocs.io/en/latest/license.html)

## Comparison protocol

Use identical coordinates and a 960 px longest edge for the SVG and unchanged source PDF region. Render SVG through resvg with system fonts disabled. The diagnostic reports mean 8×8 block SSIM across RGB after black compositing. Foreground IoU uses alpha ≥ 128 against an unpainted background or a maximum channel distance greater than 24 from an evidenced opaque backdrop. Foreground IoU is a proxy when no ground-truth mask is available. This local comparison keeps the same crop and uses no post-render alignment. M07 owns the formal evaluation protocol and acceptance report.
