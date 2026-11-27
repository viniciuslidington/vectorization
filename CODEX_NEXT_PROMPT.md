# Codex — Spec alignment and M00 readiness

Read README.md, AGENTS.md, CONTEXT.md, specs/README.md, all specs relevant to M00, docs/PROJECT_STATE.md, docs/adr/ and tasks/M00-foundation.md. Inspect the actual repository and your previous assessment.

Treat the specs as the proposed implementation baseline, not as implemented functionality. Reconcile them with existing code, contracts and prior decisions; identify conflicts by file and requirement ID. Preserve existing user changes. Do not silently overwrite or rename approved interfaces. Provide:
1. Current repository state and existing work (with evidence).
2. Spec gaps, contradictions and license/security risks.
3. Proposed final M00 contracts, coordinate conventions, error model and config strategy.
4. File ownership and a test plan mapping FND requirements to tests.
5. M00 readiness decision and blockers.

Do not implement M01–M10, train models, create cloud infrastructure, or claim tests/benchmarks that were not run. If the M00 implementation has not started, stop after the plan for integrator approval. If already implemented, report compatibility and a focused remediation plan. Update project state only with evidence; mark ADRs as accepted only after explicit integrator approval.
