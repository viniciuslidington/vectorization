# M08 local pipeline

Use the locked local dependencies.

```sh
uv sync --locked --all-extras
uv run --locked --all-extras logo-vectorize inspect tennis.pdf
uv run --locked --all-extras logo-vectorize process tennis.pdf --output outputs/tennis
```

`inspect` returns JSON with the document, ordered detections and configuration digest. It stops after detection. `process` prints a JSON summary and produces a v1 manifest, the approved SVGs and per-candidate quality reports. Input paths and raw exceptions are excluded from typed runtime diagnostics. Use a new output directory for each run. The exporter reserves it exclusively and publishes the staged manifest last. Approved filenames follow the page and candidate order, preserving ordinal gaps for unapproved candidates.

```text
outputs/tennis/
  manifest.json
  logo_001.svg
  logo_002.svg
  logo_003.svg
  logo_004.svg
  reports/
    logo_001.json
    ...
```

Both commands accept `--config PATH` with a v1 JSON configuration. Processing also accepts `--refine` for a single optional raster refinement and `--include-review` to export supported candidate SVGs under `review/`. Both options default to false and have `--no-...` forms to override configuration. Review output stays separate from approved SVGs. An SVG that fails structural safety validation is ineligible for export. The manifest can contain logical input and intermediate references that are held only in the run's artifact store. Its `artifacts` entries refer to delivered files with verified digests.

`limits.max_input_bytes` bounds the original file. Derived raster artifacts use the document decompression byte budget, which defaults to 256 MiB. Derived inventories and SVGs also have ceilings of 64 MiB and 8 MiB respectively. The existing pixel and structural limits continue to apply.

| Exit code | Meaning |
| --- | --- |
| 0 | All detections approved or valid empty result. For inspection, all pages are detected or empty. |
| 1 | Unexpected document or export failure. |
| 2 | Invalid or unsupported document input, invalid configuration, configured input limit or unavailable output target. |
| 3 | Partial results, unsupported page content, or a page or instance requiring review or failing processing. |

## Quality and isolation

The baseline reuses v1 parsing, detection, isolation, reconstruction, refinement and quality boundaries. Each logo gets its own processing outcome and remaining time budget within the document budget. Native extraction failures produce a typed outcome. Raster tracing is selected by its own route. Hybrid composition stays in review.

The native reference worker independently rasterizes the original PDF region with annotations disabled. When a single verified opaque page backdrop covers that crop, the pipeline derives a foreground mask from the original render and the known backdrop color. The raster route uses its original isolated crop and the detector mask when available. Both reference types are proxies. A deliberately omitted PDF backdrop needs an independently composited reference and remains in review. All mandatory M07 gates must pass before export.

The optional raster refinement evaluates at most one extra candidate. It reuses the baseline reference. Passing candidates are ranked by SSIM, foreground IoU, median color error and finally normalized segment count. A failed optional attempt preserves an already approved baseline. The full v1 manifest remains stable across fresh outputs with the same input and effective config.
