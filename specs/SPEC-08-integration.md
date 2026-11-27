# SPEC-08 — Pipeline integration, CLI and export

Target M08 | Depends on M03/M04/M05/M07 | Owner pipeline/, exporters/, CLI, integration tests.

## Behavior
- INT-01: inspect parses and detects instances without tracing; process runs parse → detect → isolate → route → extract/trace → optional refinement → quality → export. Explicit config, deterministic ordering and provenance. Use adapter interfaces from M00.
- INT-02: Isolate errors per logo; retain successful independent outputs when one fails. Document-level invalid inputs abort with typed error. Unsupported hybrid composition returns needs_review; no silent raster fallback for native paths.
- INT-03: Export approved standalone SVG files with sanitized deterministic names, local viewBox, reports and manifest. Unapproved candidates (if explicitly enabled) go to a separate review directory, not approved assets. Write atomically; no unsafe overwrite or path traversal. No external references or embedded raster for approved pure-vector/traced output.
- INT-04: Bounded evaluation/refinement loop; select highest-quality passing candidate within budget. Do not retry unsupported features indefinitely. Output contains strategy, source/page/instance IDs, bbox, provenance, warning/error codes and quality status.

## Proposed CLI (not yet implemented)
```bash
uv run logo-vectorize inspect datasets/private/tennis.pdf
uv run logo-vectorize process datasets/private/tennis.pdf --output outputs/tennis
```
Proposed exit codes: 0 all detected instances approved (or valid empty result, explicit count 0); 2 invalid input/config; 3 partial results or review/failure at instance level; 1 fatal unexpected error. Integrator freezes exact codes and CLI flags; stdout JSON or documented human output, stderr diagnostics without sensitive data.

```text
outputs/tennis/
  manifest.json
  logo_001.svg
  logo_002.svg
  logo_003.svg
  logo_004.svg
  reports/logo_001.json ...
```
File tree above is expected for a successful reference run, not generated assets. Hybrid output policy must follow approved constraints; retain native paths and only trace necessary raster regions.

Acceptance: synthetic four-vector-logo PDF -> four approved standalone SVGs and manifest; raster fixture -> approved traced SVG; partial failure -> other outputs survive; ambiguous sample -> explicit review; rerun config -> stable IDs/order; resource/security regression. Real tennis case with authorization -> four independently validated SVGs (else gate pending). Handoff baseline report before M09/M10.
