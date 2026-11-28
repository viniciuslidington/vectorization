import { useEffect, useState } from "react";
import { request } from "../../lib/api";

type AssetRequest = {
  path: string | null | undefined;
  token: string | null;
  url?: string;
  blob?: Blob;
  error?: string;
};

export function useAsset(path: string | null | undefined, token: string | null) {
  const [asset, setAsset] = useState<AssetRequest>({ path, token });
  const matches = asset.path === path && asset.token === token;
  if (!matches) {
    // Drop the previous URL before rendering. Its cleanup revokes it even if we return to this page.
    setAsset({ path, token });
  }

  useEffect(() => {
    if (!path || !token) return;
    const controller = new AbortController();
    let url: string | undefined;
    void request(path, token, { signal: controller.signal })
      .then((response) => response.blob())
      .then((blob) => {
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
        setAsset({ path, token, url, blob });
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setAsset({ path, token, error: cause instanceof Error ? cause.message : "A prévia está indisponível." });
        }
      });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path, token]);

  return {
    url: matches ? asset.url ?? null : null,
    blob: matches ? asset.blob ?? null : null,
    error: matches ? asset.error ?? null : null,
  };
}
