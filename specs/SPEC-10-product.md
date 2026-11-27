# SPEC-10 — API and product experience

Target M10 | Depends on M08 | Optional after validated CLI.

- APP-01: Upload validated files, present page preview with candidate boundaries and per-logo strategy/status. Display count as detection result, not guaranteed truth. Allow select/deselect, split/merge/adjust regions and explicit background policy; edits retain original detection and user provenance.
- APP-02: Process selected instances, show progress and independent failures; download approved SVGs individually or bundle with manifest. Distinguish review candidates from approved output. Preview against original and checkerboard/multiple backgrounds when transparency is relevant.
- APP-03: Proposed FastAPI backend and TypeScript/Next.js frontend; core remains independent. API may expose document upload, inspect, selection update, job creation/status and asset download. Freeze schemas/auth/error conventions before implementation. No required cloud for prototype.
- APP-04: Job lifecycle proposed queued/running/completed/partial/failed/cancelled. Authorization and tenant isolation per document/job/asset; configurable expiry/deletion; no client-controlled paths. No uncontrolled retries; limits, idempotency and status polling or events as appropriate.

Acceptance: local upload → detect four fixture logos → correct region if needed → choose subset → process → download matching independent SVGs; partial failure visible; access by another user rejected; unsafe file denied. No production readiness claim before load/security validation. Handoff local setup and product/infra ADR.
