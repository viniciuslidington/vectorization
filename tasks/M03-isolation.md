# M03 Logo Isolation and Strategy Routing

M03 depends on M02 at `9369548` and owns `src/logo_vectorization/isolation/`, isolation tests and the local diagnostic script. M04 and M05 consume v1 `IsolatedLogo` and its source selection, crop, mask and coordinate maps. M08 orchestrates route execution.

| Requirement | Verification |
| --- | --- |
| ISO-01 | Keep strokes and detached parts, clamp page edges, shrink margins near peers and check for original-pixel contamination. |
| ISO-02 | Round-trip local positions, verify pixel equality with the oriented source and carry the existing analysis mask. |
| ISO-03 | Route a selected vector mark on a hybrid page to native extraction. Verify original embedded image color and alpha with preserved versus removed backdrop. |
| ISO-04 | Keep intentional black paint and raster color. Omit a separate validated background explicitly. Flag baked pixels for review. |
| ISO-05 | Exercise native, raster, hybrid and review routes. Distinguish unsupported composition and invalid membership. |

See the [isolation guide](../docs/isolation.md) for the source selection contract and the [project state](../docs/PROJECT_STATE.md) for verified evidence.
