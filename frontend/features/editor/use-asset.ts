import { useEffect, useState } from "react";
import { ApiError, request } from "../../lib/api";
import { svgAspectRatio } from "./export/download";

const OUTLINE_RETRY_DELAYS = [150, 300, 600, 1000, 1500];

type AssetRequest = {
  path: string | null | undefined;
  token: string | null;
  attempt: number;
  url?: string;
  blob?: Blob;
  ratio?: number;
  error?: string;
};

export function useAsset(path: string | null | undefined, token: string | null, outlinedSvg = false) {
  const [attempt, setAttempt] = useState(0);
  const [asset, setAsset] = useState<AssetRequest>({ path, token, attempt });
  const matches = asset.path === path && asset.token === token && asset.attempt === attempt;
  if (!matches) {
    // Drop the previous URL before rendering. Its cleanup revokes it even if we return to this page.
    setAsset({ path, token, attempt });
  }

  useEffect(() => {
    if (!path || !token) return;
    const controller = new AbortController();
    let url: string | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const fetchAsset = async (retryIndex: number) => {
      try {
        const response = await request(path, token, { signal: controller.signal });
        const blob = await response.blob();
        const ratio = outlinedSvg ? await svgAspectRatio(blob) : undefined;
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
        setAsset({ path, token, attempt, url, blob, ratio });
      } catch (cause) {
        if (controller.signal.aborted) return;
        // A superseded preview may still be using the server's render slot.
        const delay = OUTLINE_RETRY_DELAYS[retryIndex];
        if (outlinedSvg && cause instanceof ApiError && cause.code === "CAPACITY" && delay !== undefined) {
          timer = setTimeout(() => void fetchAsset(retryIndex + 1), delay);
        } else {
          setAsset({ path, token, attempt, error: cause instanceof Error ? cause.message : "A prévia está indisponível." });
        }
      }
    };
    void fetchAsset(0);
    return () => {
      controller.abort();
      clearTimeout(timer);
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, token, attempt, outlinedSvg]);

  return {
    url: matches ? asset.url ?? null : null,
    blob: matches ? asset.blob ?? null : null,
    ratio: matches ? asset.ratio ?? null : null,
    error: matches ? asset.error ?? null : null,
    retry: () => setAttempt((current) => current + 1),
  };
}
