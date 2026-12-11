# Specification index

Version: 0.1 | Status: proposed baseline for integrator review.

Normative keywords MUST / SHOULD / MAY express proposed mandatory, recommended and optional requirements. Once accepted, these specs describe required behavior; tasks/ describe ownership and execution. The existing README/AGENTS remain in force. If a spec conflicts with an approved contract, stop and record the discrepancy; M00/integrator resolves it in an ADR. Thresholds are provisional engineering gates, not measured results.

| Spec | Target / consumers | Subject |
|---|---|---|
| [SPEC-00](SPEC-00-foundation.md) | M00, all | Shared contracts, coordinates, errors, tooling |
| [SPEC-01](SPEC-01-product.md) | all | Product behavior and M01 ingestion |
| [SPEC-02](SPEC-02-detection.md) | M02 | Logo instance detection |
| [SPEC-03](SPEC-03-isolation.md) | M03 | Isolation, routing and backgrounds |
| [SPEC-04](SPEC-04-native-extraction.md) | M04 | Vector-preserving extraction |
| [SPEC-05](SPEC-05-raster-tracing.md) | M05 | Raster preprocessing and tracing |
| [SPEC-06](SPEC-06-geometry.md) | M06 | Geometry and typography |
| [SPEC-07](SPEC-07-quality.md) | M07 | Dataset, metrics and gates |
| [SPEC-08](SPEC-08-integration.md) | M08 | CLI, orchestration and export |
| [SPEC-09](SPEC-09-advanced.md) | M09 | AI research and experiments |
| [SPEC-10](SPEC-10-product.md) | M10 | API and product experience |
| [SPEC-11](SPEC-11-security.md) | all | Input security and licensing |
| [SPEC-12](SPEC-12-logo-outline.md) | product | Logo outlines |
| [SPEC-13](SPEC-13-identity.md) | product web (F1) | Identity, JWT + cookie sessions, Google sign-in |
| [SPEC-14](SPEC-14-backend-architecture.md) | product web (F0–F3) | Modular monolith, settings, migrations, `/v2` API |
| [SPEC-15](SPEC-15-library-storage.md) | product web (F2) | Persistent library, object storage, retention, quotas |
| [SPEC-16](SPEC-16-processing-delivery.md) | product web (F3) | Multi-user queue and asynchronous exports |
| [SPEC-17](SPEC-17-frontend-ux.md) | product web (F4) | Frontend architecture, UI and UX |
| [SPEC-18](SPEC-18-infrastructure.md) | product web (F0, F5) | Hosting, environments, CI/CD |
| [SPEC-19](SPEC-19-launch-readiness.md) | product web (F0, F5) | Licensing, privacy, abuse, operations |

Read the corresponding existing tasks/Mxx file before implementation. Do not implement other agents' ownership. M00 must settle public contracts first. M07 can start after M00 in parallel with ingestion/detection/isolation. M04 and M05 can start in parallel after M03. M08 waits for M03/M04/M05/M07; M06 is optional for baseline; M09 and M10 follow M08.

Every PR references requirement IDs, tests, actual evidence, dependency commit, and remaining limitations. No evidence = no completed gate. Update docs/PROJECT_STATE.md through integrator review.

SPEC-13 to SPEC-19 are written in Portuguese and follow the [product roadmap](../docs/product/01-roadmap.md).
