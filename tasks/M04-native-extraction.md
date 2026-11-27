# M04 Native Vector Extraction

M04 consumes the M03 isolation handoff and owns `src/logo_vectorization/extraction/`, the local diagnostic and native extraction tests. Downstream consumers receive the existing `VectorAsset` contract.

| Requirement | Verification |
| --- | --- |
| VEC-01 | Check native path coordinates, stroke state, closed compound holes, order, rotation, clipping and transformed nested Forms. |
| VEC-02 | Check authorized font outlines, unauthorized font rejection and typed unsupported-feature handling. |
| VEC-03 | Check local viewport, background policies, disjoint paint selection and the SVG allowlist. |
| VEC-04 | Verify producer and source membership, documented adapter support and scoped failure before publication. |
| VEC-05 | Compare independently rendered fixture and private-reference candidates, recording exact conditions and proxy metrics where ground truth is absent. |

See the [extraction guide](../docs/extraction.md) and [project state](../docs/PROJECT_STATE.md).
