# ADR-002 — Modular hybrid engine
Status: proposed for integrator ratification.
Context: classical tracing, geometric reconstruction and AI solve different cases.
Decision: Python adapters, CPU-first, VTracer baseline candidate, independent quality gates; optional geometry and ML only after measured gains. M00 shared contracts before parallel implementation.
Alternatives: train end-to-end model now; write all kernels in Rust; cloud-first service. Deferred because quality baseline and operational requirements not established.
Consequences: separate dependencies, mockable interfaces and benchmarks; later optimize measured hotspots and approve licenses.
