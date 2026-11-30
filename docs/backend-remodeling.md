# Backend remodeling proposal

Status: proposed. This plan covers the local FastAPI product and its existing vectorization pipeline.

## Current execution

| Area | Observed behavior | Consequence to measure |
| --- | --- | --- |
| Upload and inspection | The HTTP handler receives bounded bytes and waits for ingestion and detection in a thread pool. | The upload response includes preview generation and detection time. |
| Job coordination | One FIFO drain executes one job at a time. The runner processes regions sequentially. | A long raster job can delay a small native PDF job. |
| Cancellation | Cancelling a job invalidates the result and clears published assets. The runner checks cancellation between regions. | Active native work can still occupy the execution slot until the region returns. |
| Region preparation | Each region forks its artifact index, resolves the page inventory when stored externally, builds a candidate and creates a pipeline. | Multiple regions from one page can repeat inventory validation and preparation. A fork shares immutable bytes but copies the index. |
| Native adapters | Ingestion, extraction, crop, trace and raster rendering use bounded subprocesses. Retry and quality evaluation can add subprocess calls. | Startup, IPC, rendering and scoring contribute separately to wall time. Changing isolation requires a security decision. |
| Delivery | Jobs and workspaces use process memory. Print exports and outlined SVG downloads share one render slot and regenerate output on each request. The editor polls jobs every 400 ms. | Repeated downloads spend CPU again. Polling and queue times should be measured separately. Process restart clears workspaces by design. |

Sources: [local API decision](adr/ADR-005-local-product-api.md), [worker isolation decision](adr/ADR-006-local-worker-security.md), [jobs](../src/logo_vectorization/product/jobs.py), [region processing](../src/logo_vectorization/product/selected.py), [print rendering](../src/logo_vectorization/product/printing.py).

## Local timing sample

An instrumented run at commit `3693a48` used the in-process FastAPI test client on macOS ARM64. It measured from HTTP upload through inspection, from job creation to its terminal status as observed with 100 ms polling, and the server-side print requests for the first approved region. The two runs were sequential on one host.

| Fixture | Upload and inspection | Job wall time | First PDF A2 | First PNG A2 at 300 DPI |
| --- | ---: | ---: | ---: | ---: |
| Synthetic PDF, four native regions | 2.66 s | 16.47 s | 0.59 s | 18.42 s |
| Framed JPEG, one raster region with transparency | 0.54 s | 4.44 s | 1.26 s | 6.16 s |

The PDF job launched four extraction, four source-reference and four evaluation-render subprocesses. The JPEG job launched one crop, two trace and three evaluation-render subprocesses. These counts include successful implementation retries and checks. Subprocess elapsed timings combine startup, IPC and computation. An initial run hit the test helper's 20-second poll budget on the PDF. The figures are observations from single completed cases and do not establish a production percentile or explain the source of the run-to-run variation. A2 at this density uses 4,961 × 7,016 pixels, roughly 35 million pixels per render.

## Proposed modules

Keep a modular monolith and the existing `/v1` contract. The FastAPI adapter owns transport concerns including authentication, body limits and error mapping. The application modules own workflow behavior, and the pipeline retains the existing vector-first and quality policies.

| Module | Interface and responsibility |
| --- | --- |
| Workspace and selection | Authorizes access and captures an immutable processing snapshot with the document, selection revision, origin relationships and effective configuration. Original detection remains immutable. |
| Job manager | Accepts the snapshot and idempotency key, admits work, exposes progress and cancellation, and commits region results in selection order. Resource capacity is enforced for the full lifetime of running work. |
| Region processor | Receives the prepared page, region, context and deadline. It runs the existing extraction or tracing strategy, evaluation and export preparation. A preparation scope reuses verified page inventories and origin indexes within one job. |
| Worker execution | Runs bounded, isolated calls and reports elapsed time and outcomes. Define the shared behavior around deadline propagation, cancellation, and output limits. Stage-specific payload validation stays in its current module. |
| Artifact delivery | Resolves authorized approved SVGs and produces requested layouts. Deduplicate identical in-flight exports and reuse completed bytes under a workspace-scoped size and lifetime budget. Publish complete outputs atomically. |

These are responsibility boundaries. Create a new package or adapter where separation earns its cost, such as when an in-process coordinator needs an interchangeable test executor or a persistent store is later required.

## Delivery sequence

1. **Make the work measurable.** Capture upload, queue wait, per-region stage duration, retries, export latency, cancellation-to-slot-release time and peak parent plus child RSS. Use structured timings with opaque identifiers. Keep filenames, tokens and artwork data out of metrics. Use native PDF, multi-region PDF and framed raster controls, and repeat with simultaneous inspection and export.
2. **Reuse preparation within a job.** Validate and decode each external page inventory once, index detected origins and selected neighbors by page, and assemble region plans before execution. Keep per-region derived byte limits and stores independent. Test that outcome order, SHA-256, quality reports and edit lineage agree with the current pipeline on fixed fixtures. Compare semantically stable values separately from timing-dependent configuration.
3. **Bound execution and make cancellation effective.** Start with one processing slot as the control. Test another slot on the same workloads. Select concurrency from throughput, p95 latency, peak memory and long-job interference. Keep native workers isolated per call, cap simultaneous inspection, processing and print work under a shared host budget, and propagate one deadline plus cooperative cancellation to each call. An interrupted worker must exit and release its slot and temporary artifacts, and no late success may overwrite a cancelled or revoked result.
4. **Reuse repeated exports.** Use the workspace scope, verified SVG digest, outline style, format, size, margin, DPI and renderer version in the cache key. Authorization is checked on the initial request and before returning a generated or cached result. Deduplicate in-flight requests under the same key, expire cached bytes with their workspace, and measure repeated downloads separately from fresh exports. Stream large responses where it avoids an observed full-size copy.
5. **Consider durability when restart recovery is a product requirement.** Evaluate SQLite metadata and governed local artifact files if jobs must survive restart. Define purge, crash recovery, ownership and migration behavior before changing the accepted memory-only lifecycle. This is a separate decision from the performance work.

Record raster draw and encode timings before tuning fresh exports. Benchmark 150, 300 and 600 DPI against the same SVG. Cache hits improve repeated downloads, while draw and encode changes are required to reduce first-download CPU cost. If fresh print requests remain long, a background export endpoint can expose queueing and progress as a later API addition.

## Acceptance

- Preserve the v1 request and response contracts, selection conflicts, idempotency, and indistinguishable absence for foreign resources. Revocation and cancellation must prevent publication, including when worker completion races with them.
- Preserve source-to-output alignment, transparent corners, SVG and PDF vector geometry, print dimensions, existing quality thresholds and output limits.
- Report p50 and p95 for a repeatable benchmark set with enough trials, plus throughput, failure rate, and peak memory. Compare runs on the same machine, fixture bytes and configuration. Assess job waiting and export wait independently.
- Add concurrency tests for completion, cancellation, timeouts and deletion before increasing the default slot count. Verify bounded temporary artifacts and that one rejected optional candidate leaves a completed baseline available.
