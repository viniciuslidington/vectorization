# M00 Foundation and Domain Contracts

M00 supplies the installable package, reusable domain contracts and validation tooling for the other targets. It has no implementation dependencies. It owns `src/logo_vectorization/core/`, the v1 schema, foundation fixtures, tests, and packaging and CPU checks. Downstream targets own their external engines, I/O and algorithm implementations.

| Requirement | Deliverable and acceptance evidence |
| --- | --- |
| FND-01 | Locked Python 3.12 install, wheel and schema import in a fresh environment. Run pytest, Ruff, mypy and the fixture drift check on CPU. |
| FND-02 | Typed models, versioned schema, artifact references and round-trip coverage for valid examples plus rejection of invalid reference graphs. |
| FND-03 | SHA-256 identity, zero-based page and paint-order IDs, deterministic reading order and repeatable serialized fixtures. |
| FND-04 | Explicit native, display, pixel and local frames. Cover offset PDF crops at four rotations, EXIF orientations, clipping and invalid geometry. |
| FND-05 | Typed diagnostics and distinct empty, review, unsupported, failed and partial outcomes. Cover score provenance and unavailable quality metrics. |

The [implementation and traceability plan](../docs/M00-readiness.md) records the original readiness assessment. The [v1 contract guide](../docs/foundation/contracts-v1.md) is the implementation handoff. The integrator selects the reviewed baseline commit for M01 and M07 and records evidence in [project state](../docs/PROJECT_STATE.md).
