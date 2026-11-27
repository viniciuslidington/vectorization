# M01 Document Intelligence

M01 inspects local PDF, PNG, JPEG and WebP input and returns the M00 `Document` contract. Each page contains its content type, paint inventory, normalized bounds, source references, static preview and any background or unsupported-feature evidence.

## Use from Python

```sh
uv sync --locked --extra ingestion
uv run --locked --extra ingestion pytest tests/ingestion
```

```python
from pathlib import Path

from logo_vectorization.core import canonical_json, resolve_config
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore

config = resolve_config()
store = MemoryArtifactStore()
source = store.add_file(Path("input.pdf"), config=config)
document = IngestionParser(store).parse_document(source, config)
print(canonical_json(document).decode("utf-8"))

preview = document.pages[0].preview
if preview is not None:
    preview_png = store.resolve(preview.artifact)
```

`add_source` accepts bytes already in memory. An external store can implement bounded reads and batch publication through `ArtifactStore`. The original bytes remain addressable by SHA-256 and the store receives preview bytes after successful inspection. File extensions have no role in format validation. Inputs are classified from their signatures and decoder, and provider-supplied format hints must agree.

## M02 handoff

- Use canonical `VisualComponent.bbox` values for grouping. Native PDF bounds use PDF user coordinates. The page affine includes effective crop and display rotation. Source raster uses original pixels, with EXIF orientation included in the page affine. The preview has a separate pixel-to-page affine and is for analysis.
- PDF paint ordinals can have gaps. They retain the adapter's ordering and source selectors of the form `paint:<ordinal>`. A combined fill and stroke uses the fill ordinal and carries the stroke ordinal in metadata. Metadata includes available style, opacity, clip count and image placement. Image placement coefficients are in the adapter's unrotated PDF display frame. Preserve raw source selectors for any later reconstruction.
- Unused image resources and invisible text do not determine page classification. Shading and complex graphics features carry explicit tags. The adapter cannot match nontrivial clips to individual image and text paints on every page. These candidates are marked `unknown`. A page with unresolved nonpath clipping and no vector path is classified `unsupported`. PDF text outline availability and complex composition remain extraction questions. The inventory does not resolve overpainting into exact visible masks.
- Background evidence is non-destructive. The PDF rule considers the first visible rectangle with an opaque fill covering at least 95% of the page. The rectangle can have a thin stroke. Coverage measures the clipped fill area. The raster rule uses a uniformly colored opaque sampled perimeter and reports the matching sample fraction. Source alpha, source mode, EXIF orientation and available color metadata are recorded. Preview PNGs preserve alpha and omit user metadata. The adapter records ICC profile identity without applying an ICC conversion to the preview. The original profile remains in the original source bytes.

PDF coordinate and paint API behavior follows the adapter documentation and the synthetic rotation and crop tests. [PyMuPDF Page API](https://pymupdf.readthedocs.io/en/latest/page.html) · [PyMuPDF paint sequence API](https://pymupdf.readthedocs.io/en/latest/functions.html#Page.get_bboxlog) · [Pillow image formats](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html)

## Input policy and limits

- The worker accepts bytes through a pipe, with a cleared environment, scratch working directory, bounded output and document timeout. macOS Seatbelt, when present, denies network access and filesystem writes beyond the inherited output descriptor. It allows filesystem reads. The Linux worker uses an address-space limit and a spool file cap. The Linux implementation needs external filesystem and network isolation before deployment with arbitrary untrusted input. The Linux worker was not exercised on this host.
- Static PDF rendering disables annotations. Preflight rejects encrypted and repaired files, known unsafe actions, embedded-file declarations and external streams. SVG and animated raster are outside the supported input subset. This policy and subprocess limits complement the native decoders. They do not constitute a complete audit of PDF constructs or native dependencies.
- M01 uses fallback operational caps of 50,000 components and 250,000 path segments per page, 256 MiB estimated decoded work per document and 1 GiB of address space on Linux. Explicit M00 limit configuration takes precedence. The estimates account for decoded surfaces, while exact native heap accounting and preflight of every PDF inline stream remain limited. Large physical PDF dimensions are handled through a bounded preview. The product has no measured throughput or latency baseline.

See [ADR-004](adr/ADR-004-ingestion-adapters.md) for dependency choices and terms.
