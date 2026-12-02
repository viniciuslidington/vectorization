import type { Box, PageView, Region } from "../../lib/api";

export function displayPercent(normalized: number) {
  return Number((normalized * 100).toFixed(6));
}

export function containsInk(box: Box, origin: Box) {
  return Math.max(box[0], origin[0]) < Math.min(box[2], origin[2]) &&
    Math.max(box[1], origin[1]) < Math.min(box[3], origin[3]);
}

export function isBox(box: Box) {
  return box.every((value) => Number.isFinite(value) && value >= 0 && value <= 1) &&
    box[0] < box[2] && box[1] < box[3];
}

export function cutRegion(region: Region, page: PageView, direction: "horizontal" | "vertical") {
  const [left, top, right, bottom] = region.bbox;
  const midX = (left + right) / 2;
  const midY = (top + bottom) / 2;
  const boxes: [Box, Box] = direction === "vertical"
    ? [[left, top, midX, bottom], [midX, top, right, bottom]]
    : [[left, top, right, midY], [left, midY, right, bottom]];
  return boxes.map((bbox) => ({
    ...region,
    id: crypto.randomUUID(),
    bbox,
    confirmed: false,
    origin_ids: region.origin_ids.filter((id) => page.detection.instances.some(
      (origin) => origin.id === id && containsInk(bbox, origin.bbox),
    )),
  }));
}

export function mergeRegions(regions: Region[]): Region {
  const first = regions[0];
  const bbox = regions.reduce<Box>(([a, b, c, d], { bbox: [x, y, u, v] }) =>
    [Math.min(a, x), Math.min(b, y), Math.max(c, u), Math.max(d, v)], first.bbox);
  return {
    ...first,
    id: crypto.randomUUID(),
    bbox,
    confirmed: false,
    origin_ids: Array.from(new Set(regions.flatMap((region) => region.origin_ids))),
    enabled: regions.some((region) => region.enabled),
    background: regions.every((region) => region.background === first.background) ? first.background : "needs_review",
  };
}
