# M10 Local product prototype

| Requirement | Evidence |
| --- | --- |
| APP-01 | The browser presents an authenticated page preview, original detections, strategy and region overlays. It supports selection, normalized bounds, split, merge and explicit background policies. The versioned API retains original detections and actor provenance. Browser cases cover edits, a subset of four candidates, and page/preview races. |
| APP-02 | Jobs report progress and independent region outcomes. The browser compares an approved SVG with the original crop on three backgrounds and downloads approved results individually or as a ZIP. Browser cases verify individual SVG bytes against the bundle, matching selected IDs, SHA-256 digests, and a partial result with one region in review. |
| APP-03 | FastAPI v1 and the static Next.js editor run on the same loopback origin. A product API test checks which static paths can be served and rejects a foreign origin. The [ADR](../docs/adr/ADR-005-local-product-api.md) and [local launch guide](../docs/product-api.md#browser-editor) record the contract and workflow. |
| APP-04 | Workspace authentication, tenant isolation, expiry, deletion and resource limits are enforced by the service. The bounded queue supports polling, cancellation and idempotency. API tests cover expiry and queue behavior. Browser acceptance covers rejection of a mislabeled active document and denial of document, job and approved artifact access by another workspace. |

The local acceptance uses generated fixtures and a live Chromium browser. The desktop and 390-pixel viewport render the editor without horizontal overflow. Hosted CI and production-level load, threat and distribution review remain separate gates.

The editor follow-up verifies that typed bounds are saved with the job, invalid drafts cannot start a job, and the UI explains the 64-region limit before submission. The 390-pixel keyboard flow checks focus and panel order. Comparison tests cover the visible crop and the dark loading state.
