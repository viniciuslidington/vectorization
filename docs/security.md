# Local security and evidence

The CLI and product API accept untrusted document bytes only through supported input adapters. Resource defaults and their override units are in the [v1 contract](foundation/contracts-v1.md#outcomes-and-policies). The [worker and licensing ADR](adr/ADR-006-local-worker-security.md) describes the local boundary, supported hosts and deployment limitations.

Linux requires an enabled Landlock ABI 3 or newer on x86-64 or ARM64 and the host libseccomp shared library. On Debian and Ubuntu this library is provided by `libseccomp2`. The OS worker policy also applies when running through uv or a container. The sandbox probe confirms that the selected operating system can enforce the policy.

```sh
uv sync --locked --all-extras
uv run --locked --all-extras pytest -q tests/security
```

| Requirement | Verification and evidence |
| --- | --- |
| SEC-01 | Ingestion tests reject invalid and encrypted formats, excessive input bytes, pixels, decompression, page count, paint and path complexity, and enforce a document timeout. The SVG evaluation suite checks structural budgets and renderer deadlines. The subprocess probe reads its input and returns output through standard streams while denying a synthetic private file read, a new file write, a child executable and loopback TCP and UDP. |
| SEC-02 | PDF preflight and native extraction reject unsupported active and external features. Evaluation rejects malformed XML, scripts, events, foreign objects, unsafe CSS and external resources. The exporter independently checks the SVG subset and blocks unsafe output even when review artifacts were explicitly requested. |
| SEC-03 | The repository ignores private input and output paths used by the project. Foundation tests reject unsafe artifact addressing. CLI tests exercise controlled directories, symlink rejection and deterministic manifest publication. API tests check same-origin enforcement, bounded uploads, sanitized errors, revocation, cross-workspace resource denial and expiry. Browser cases use synthetic inputs and same-origin requests. |
| SEC-04 | The dependency and artifact terms are recorded in the [ADR](adr/ADR-006-local-worker-security.md#dependency-and-artifact-terms). The public benchmark fixtures are synthetic and the locked production environment has no model weights. |

Physical export uses the same workspace authorization as the approved SVG download and checks access again before delivery. It validates the SVG subset inside the existing filesystem and network sandbox. Physical and outlined SVG exports share one render slot. Physical export has a 128 MiB output cap and a 30-second deadline, further bounded by the configured instance deadline. Print PNG at 150 or 300 DPI allows up to 8,192 pixels per side and 40 million pixels total. At 600 DPI, those bounds rise to 16,384 pixels per side and 144 million pixels total. Above 8 million pixels, the worker renders in strips to stay inside its memory cap. Above 40 million pixels, it has up to 120 seconds within the configured instance deadline. The product API regression checks foreign access, invalid margins, PNG bounds, vector output and revocation after job deletion.

## Advisory checks

The 2026-11-27 advisory checks reported no known findings for the locked production Python packages with pip-audit 2.10.1 and the production npm dependency tree with npm audit. The checks query package advisory services using dependency metadata. Coverage is limited to known advisories in those services and does not enumerate embedded native libraries, host OS updates or new advisories.

```sh
audit_requirements=$(mktemp)
uv export --locked --all-extras --no-dev --no-emit-project --no-hashes \
  --output-file "$audit_requirements"
uvx pip-audit==2.10.1 --no-deps --disable-pip -r "$audit_requirements"
npm --prefix frontend audit --omit=dev
```
