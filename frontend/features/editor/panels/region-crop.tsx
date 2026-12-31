import type { PageViewV2, RegionV2 } from "../../../lib/api/types";
import { resolveApiMediaUrl } from "../media-url";

const FRAME_WIDTH = 160;
const FRAME_HEIGHT = 96;

/** Shows one region of the page preview, cropped with CSS and scaled to fit the figure. */
export function RegionCrop({ page, region, alt }: { page: PageViewV2; region: RegionV2; alt: string }) {
  const src = resolveApiMediaUrl(page.preview_url);
  const [left = 0, top = 0, right = 1, bottom = 1] = region.bbox;
  const cropWidth = (right - left) * page.width;
  const cropHeight = (bottom - top) * page.height;
  if (!src || cropWidth <= 0 || cropHeight <= 0) return null;

  const scale = Math.min(FRAME_WIDTH / cropWidth, FRAME_HEIGHT / cropHeight);
  return (
    <div className="region-crop" style={{ width: cropWidth * scale, height: cropHeight * scale }}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={src}
        alt={alt}
        style={{
          width: page.width * scale,
          height: page.height * scale,
          left: -left * page.width * scale,
          top: -top * page.height * scale,
        }}
      />
    </div>
  );
}
