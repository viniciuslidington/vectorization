# ADR-006 — Local worker isolation and dependency licensing

Status: implemented for the local CLI and loopback prototype.

Native ingestion, extraction, raster cropping, tracing and both reference renderers start through one Python bootstrap. The bootstrap applies OS restrictions before importing a native adapter or reading its input. The parent passes bounded data through inherited standard streams. It uses a cleared or fixed environment, an empty working directory, bounded output, and a deadline. Launch failure prevents the adapter from running.

On Linux x86-64 and ARM64, the worker requires Landlock ABI 3 or newer enabled in the host kernel and the host's `libseccomp.so.2`. Landlock grants reads for the trusted runtime, package and system resource paths. It denies new file writes, process execution and access to file contents outside those paths. The seccomp filter blocks socket creation, socket pairs, io_uring and several cross-process read or descriptor operations. On macOS, Seatbelt denies network access, process execution and filesystem writes. It restricts data reads to the Python installation and package, selected system resources, and exact import directories needed for package discovery. Parent-opened input and output streams remain available on both systems. [Linux Landlock documentation](https://www.kernel.org/doc/html/latest/userspace-api/landlock.html) · [libseccomp source and license](https://github.com/seccomp/libseccomp/blob/main/LICENSE)

The trusted installation includes Python startup files and editable-package loaders. The operating-system policies retain metadata and IPC operations outside the subset they enforce. The macOS implementation relies on the legacy `sandbox_init` interface and uses deadlines and semantic limits for native memory and work. Linux additionally uses worker address-space limits. Parent-side raster decoding, SVG subset checks and numerical evaluation rely on bounded inputs and cooperative deadlines. Deployment needs a separate review of the parent process, OS policy, resource accounting, operational isolation and dependency builds.

## Dependency and artifact terms

The [Python lock](../../uv.lock) and [browser lock](../../frontend/package-lock.json) record exact resolved packages. The following inventory covers the components that process documents, render artifacts or contribute bundled visuals.

| Component | Terms and scope |
| --- | --- |
| Pillow 13.0.0 | MIT-CMU according to package metadata. Distribution must also account for the codecs and native libraries shipped in the selected wheel. [Pillow license](https://github.com/python-pillow/Pillow/blob/main/LICENSE) |
| PyMuPDF 1.28.2 and MuPDF | GNU AGPL v3 or separate Artifex commercial terms. The local evaluation uses the public package. Assess the actual packaging and service model before external availability. Obtain commercial terms or verify AGPL compliance with the integrator. [Artifex licensing](https://pymupdf.io/licensing) |
| VTracer 0.6.15 | MIT. It is the selected local tracer. [VTracer source](https://github.com/visioncortex/vtracer) |
| Potrace 1.16 | GPL-2.0-or-later, with separate commercial terms available. It is a dependency option outside the runtime lock. Adding it would reopen distribution review. [Potrace author and terms](https://potrace.sourceforge.net/#license) |
| Geometry and numerical evaluation | Polygon refinement is repository MIT code. svgpathtools 1.8.0 is MIT. NumPy 2.5.5 metadata lists BSD-3-Clause, 0BSD, MIT, Zlib and CC0-1.0. SciPy 1.18.1 and scikit-image 0.26.0 have BSD-style project licenses and include additional notices for bundled components. See the installed wheel license files when distributing binaries. |
| resvg-py 0.5.0 | MIT for the Python binding. Upstream resvg offers MIT or Apache-2.0 in current releases. Use the actual bundled Rust releases and their notices for binary distribution. [Binding license](https://resvg-py.readthedocs.io/en/latest/license.html) · [Upstream renderer](https://github.com/linebender/resvg) |
| Runtime isolation | macOS libraries are platform-provided. Linux Landlock is kernel-provided. The application dynamically uses host libseccomp, which publishes LGPL terms. [libseccomp license](https://github.com/seccomp/libseccomp/blob/main/LICENSE) |
| Browser editor | Next.js 16.4.6 and React 19.3.1 report MIT. Phosphor React 2.1.10 reports MIT. Geist 1.9.2 includes fonts under OFL-1.1. Preserve the font and icon notices in distributions. [Geist license](https://github.com/vercel/geist-font/blob/main/LICENSE.txt) · [Phosphor React license](https://github.com/phosphor-icons/react/blob/master/LICENSE) |
| PDF source fonts | The outline route requires explicit authorization of the embedded font digest. Verify the right to reproduce outlines for a particular source and use. The engine does not distribute client font files. [Native extraction policy](../extraction.md) |
| Fixtures and datasets | Public CI uses synthetic inputs from the repository and generator code, under the project MIT license. M07 and M09 reports record synthetic dataset provenance. Client PDFs, logos and their derived evidence stay local. [Project license](../../LICENSE) |
| Models and checkpoint weights | The production lock contains no models or weights. The M09 research inventory records the exact separate checkpoints and training-data terms. [M09 artifact sources](../m09-model-sources.md) |

The package inventory does not cover the full native dependency tree of every platform wheel. A proprietary distribution or hosted release requires a separate review of the package terms, binary dependency notices and output permissions. There is no product deployment approval in this ADR.
