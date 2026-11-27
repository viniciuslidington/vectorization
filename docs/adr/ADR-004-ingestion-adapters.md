# ADR-004 — Local document ingestion adapters

Status: implemented for local evaluation, proposed for integrator ratification.

M01 uses PyMuPDF 1.x for PDF paint inventory, coordinates and static previews, and Pillow for single-frame PNG, JPEG and WebP. A single PDF adapter avoids reconciling paint order and page coordinates across engines at this stage. Pinning PyMuPDF below 2.0 keeps the implementation on the API used for validation and avoids installing unrelated model runtimes. Both libraries are optional via the `ingestion` extra and stay behind the M00 `DocumentParser` boundary. A subprocess limits analysis time and keeps decoder objects out of the host process.

Pillow 13.0.0 reports MIT-CMU. PyMuPDF 1.28.2 reports a choice of GNU AGPL 3.0 or an Artifex commercial license. This selection is for the local evaluation target. Review component licenses and terms, including bundled native libraries and fonts, before proprietary distribution or deployment. A different producer can implement the same protocol, but its PDF selectors and preview output require separate validation. [Pillow license](https://github.com/python-pillow/Pillow/blob/main/LICENSE) · [PyMuPDF license terms](https://pymupdf.readthedocs.io/en/2.0/about.html#license-and-copyright)
