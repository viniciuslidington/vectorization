# M02 Multi Logo Detection

M02 depends on M01 at `7b3ff8f`. It owns `src/logo_vectorization/detection/`, detection fixtures and a local diagnostic. M03 consumes instance membership, masks, coordinate transforms and review states. M07 consumes confirmed and reviewed detection results under the v1 contracts.

| Requirement | Verification |
| --- | --- |
| DET-01 | Blank PDF and uniform raster return zero. Four-mark horizontal, vertical, grid and raster layouts derive count from content. |
| DET-02 | Disconnected symbols, glyphs and taglines are grouped. Native dark shapes remain primary while the shared backdrop is recorded as a dependency. Transparent raster masks preserve holes. |
| DET-03 | A PDF with reversed paint order returns canonical reading order. Repeated runs serialize identically. Inline and referenced inventory agree. |
| DET-04 | Overlap, near groups, mixed composition and an uncertain raster border return review evidence. Unsupported and resource-limited cases have distinct typed outcomes. |
| Synthetic detection gate | Run the fixed synthetic acceptance test at bbox IoU ≥ 0.75, record false positives/negatives, F1, exact-count accuracy, splits and merges. |

The oversized smooth stroke from the M01 diagnostic and its anisotropic transformed variant are regression cases. The private `tennis.pdf` run confirmed four candidates in visual order, with synthetic tests covering the filled and stroked backdrop and dense regions that triggered the original failure. See the [detection guide](../docs/detection.md) and [project state](../docs/PROJECT_STATE.md).
