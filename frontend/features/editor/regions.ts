import type { Box } from "../../lib/api";

export function displayPercent(normalized: number) {
  return Number((normalized * 100).toFixed(6));
}

export function containsInk(box: Box, origin: Box) {
  return (
    Math.max(box[0], origin[0]) < Math.min(box[2], origin[2]) &&
    Math.max(box[1], origin[1]) < Math.min(box[3], origin[3])
  );
}

export function isBox(box: Box) {
  return (
    box.every((value) => Number.isFinite(value) && value >= 0 && value <= 1) &&
    box[0] < box[2] &&
    box[1] < box[3]
  );
}
