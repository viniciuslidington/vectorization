# M03 Isolation and Strategy Routing

M03 turns a confirmed or review candidate into a v1 `IsolatedLogo` for M04/M05/M08. It preserves the source and reports the local canvas, original references, crop when available, background policy and strategy. A route describes the next processing step. Hybrid approval and independent vector quality remain downstream gates.

## Inspect a document

```sh
uv sync --locked --extra ingestion --extra detection --extra isolation
uv run --locked --extra ingestion --extra detection --extra isolation \
  python scripts/inspect_isolation.py input.pdf outputs/isolation --background preserve
```

The diagnostic writes page overlays, any original-resolution raster crops and `isolation.json`. Use `--background transparent` to request removal of an evidenced shared vector backdrop. `--margin 0.04` pads each side by 4% of the detected extent on that axis. Set it to zero to request the smallest region around the selected mark. Keep private input and generated reports under ignored paths.

## Coordinate and adapter handoff

- Use `BaselineIsolator(store).isolate_page(page, detection_result, config)` when the whole detection result is available. It uses peer instance bounds and selected/unselected paint memberships to keep margins away from adjacent marks. `isolate_logo(page, logo, config)` implements the shared protocol, also checks unselected native paints, and omits optional padding for a raster shared among instances when peer boxes are unavailable.
- The isolator starts with the detected bounds and unions the required native paint and mask extents. It clips padding at the page edge, reduces it when it conflicts with a neighbor and routes already overlapping core content to review. A pixel crop rounds outwards at the source raster grid and rechecks neighboring regions after rounding.
- `IsolatedLogo.bbox` is the chosen displayed-page region. `local_to_page` maps the zero-origin SVG canvas, with dimensions in displayed page-native units, to normalized page space. Its inverse maps placement and vector geometry into the local canvas. Crop and mask carry their own independent affines. The detector mask remains in its original analysis resolution.
- The v1 source selector continues to point to the original artifact and page. Its producer is `isolation_selection`, version `1`. Call `read_selection(isolated)` to recover each paint's role, ID and original adapter/object selector in paint order. Roles distinguish primary paint, shared dependencies, backdrop and intentionally omitted backdrop. Keep this handoff with the original source for extraction.

## Strategy and background policy

| Local content and support | Route |
| --- | --- |
| Supported vector paint, including a separately evidenced vector backdrop when retained | `native_extraction` |
| Supported standalone or embedded image with a source pixel crop | `raster_tracing` |
| A supported vector/image composition, including an image with a retained shared vector backdrop | `hybrid` |
| Ambiguous overlap, unresolved composition or unsupported source crop | `needs_review` |

The default is `preserve`. M03 retains evidence for an explicit `transparent` policy and can omit a separate, validated vector backdrop without altering selected paints or image pixels. It keeps originally transparent raster boundaries when available. A translucent edge already composited into a raster background requires review, as does a baked opaque background. The implementation does not erase pixels by color. Choosing `needs_review` explicitly defers the background decision.

Standalone PNG, JPEG and WebP crops use source pixels after EXIF orientation, with no resampling. PNG crop encoding keeps supported color modes, alpha and an available compatible ICC profile. CMYK and other unsupported source modes require review. Embedded PDF images require a single resolvable image resource, a positive axis-aligned placement and no unresolved clipping. A matching separate soft mask is retained. Inline resources, ambiguous repeated alpha resources and transformed or complex image compositions require review. PDF stream bytes and raster inputs stay behind the existing local worker policy, including the platform limits documented for ingestion.
