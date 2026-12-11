"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSaveSelection } from "../../../lib/api/hooks";
import type { Background, Box, DocumentDetailView, PageViewV2, RegionV2, SelectionV2 } from "../../../lib/api/types";
import { containsInk, displayPercent, isBox } from "../regions";

export const MAX_JOB_REGIONS = 64;

function toBox(bbox: number[]): Box {
  return [bbox[0] ?? 0, bbox[1] ?? 0, bbox[2] ?? 1, bbox[3] ?? 1];
}

function boundsValues(region: RegionV2): string[] {
  return region.bbox.slice(0, 4).map((value) => String(displayPercent(value)));
}

function cutRegionV2(region: RegionV2, page: PageViewV2, direction: "horizontal" | "vertical"): RegionV2[] {
  const [left, top, right, bottom] = toBox(region.bbox);
  const midX = (left + right) / 2;
  const midY = (top + bottom) / 2;
  const boxes: [Box, Box] =
    direction === "vertical"
      ? [
          [left, top, midX, bottom],
          [midX, top, right, bottom],
        ]
      : [
          [left, top, right, midY],
          [left, midY, right, bottom],
        ];
  return boxes.map((bbox) => ({
    ...region,
    id: crypto.randomUUID(),
    bbox,
    confirmed: false,
    origin_ids: region.origin_ids.filter((id) =>
      page.detection.instances.some((origin) => origin.id === id && containsInk(bbox, toBox(origin.bbox))),
    ),
  }));
}

function mergeRegionsV2(regions: RegionV2[]): RegionV2 {
  const first = regions[0];
  const bbox = regions.reduce<Box>(
    ([a, b, c, d], { bbox: raw }) => {
      const [x, y, u, v] = toBox(raw);
      return [Math.min(a, x), Math.min(b, y), Math.max(c, u), Math.max(d, v)];
    },
    toBox(first.bbox),
  );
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

export function useSelectionDraft(
  document: DocumentDetailView | undefined,
  serverSelection: SelectionV2 | undefined,
  initialRegionId?: string | null,
  onRegionFocusChange?: (regionId: string | undefined) => void,
) {
  const docId = document?.id ?? null;
  const saveMutation = useSaveSelection(docId);

  const [regions, setRegions] = useState<RegionV2[]>([]);
  const [past, setPast] = useState<RegionV2[][]>([]);
  const [future, setFuture] = useState<RegionV2[][]>([]);
  const [pageIndex, setPageIndex] = useState(0);
  const [active, setActiveState] = useState<string | undefined>(undefined);
  const [marked, setMarked] = useState<Set<string>>(() => new Set());
  const [dirty, setDirty] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string[]>>({});
  const [draftError, setDraftError] = useState("");
  const syncedRevisionRef = useRef<number | null>(null);
  const syncedDocIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!document || !serverSelection) return;
    if (syncedDocIdRef.current === document.id && syncedRevisionRef.current === serverSelection.revision) {
      return;
    }
    syncedDocIdRef.current = document.id;
    syncedRevisionRef.current = serverSelection.revision;

    const list = serverSelection.regions;
    const requested = initialRegionId ? list.find((r) => r.id === initialRegionId) : undefined;
    const firstPage = requested?.page_index ?? document.pages[0]?.index ?? 0;
    const initialActive = requested?.id ?? list.find((r) => r.page_index === firstPage)?.id;

    setRegions(list);
    setPast([]);
    setFuture([]);
    setPageIndex(firstPage);
    setActiveState(initialActive);
    setMarked(new Set());
    setDrafts({});
    setDirty(false);
    setDraftError("");
  }, [document, initialRegionId, serverSelection]);

  const setActive = useCallback(
    (id: string | undefined) => {
      setActiveState(id);
      onRegionFocusChange?.(id);
    },
    [onRegionFocusChange],
  );

  const page = document?.pages.find((item) => item.index === pageIndex);
  const visible = regions.filter((region) => region.page_index === pageIndex);
  const selected = visible.find((region) => region.id === active);
  const enabledCount = regions.filter((region) => region.enabled).length;
  const firstBackground = regions[0]?.background;
  const sharedBackground =
    regions.length > 0 && regions.every((region) => region.background === firstBackground)
      ? firstBackground
      : undefined;
  const pendingDrafts = Object.keys(drafts).length > 0;

  const commitChange = useCallback((next: RegionV2[]) => {
    setRegions((current) => {
      setPast((history) => [...history.slice(-29), current]);
      return next;
    });
    setFuture([]);
    setDirty(true);
    setDraftError("");
  }, []);

  const undo = useCallback(() => {
    setPast((history) => {
      if (history.length === 0) return history;
      const previous = history[history.length - 1];
      setRegions((current) => {
        setFuture((fwd) => [current, ...fwd.slice(0, 29)]);
        return previous;
      });
      setDirty(true);
      setDrafts({});
      return history.slice(0, -1);
    });
  }, []);

  const redo = useCallback(() => {
    setFuture((fwd) => {
      if (fwd.length === 0) return fwd;
      const next = fwd[0];
      setRegions((current) => {
        setPast((history) => [...history.slice(-29), current]);
        return next;
      });
      setDirty(true);
      setDrafts({});
      return fwd.slice(1);
    });
  }, []);

  const changeRegion = useCallback(
    (id: string, fields: Partial<RegionV2>) => {
      commitChange(regions.map((region) => (region.id === id ? { ...region, ...fields } : region)));
    },
    [commitChange, regions],
  );

  const choosePage = useCallback(
    (index: number) => {
      setPageIndex(index);
      setMarked(new Set());
      const firstInPage = regions.find((region) => region.page_index === index)?.id;
      setActive(firstInPage);
    },
    [regions, setActive],
  );

  const toggleMerge = useCallback((id: string, checked: boolean) => {
    setMarked((current) => {
      const next = new Set(current);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  const editBound = useCallback(
    (index: number, value: string) => {
      if (!selected) return;
      const originalValues = boundsValues(selected);
      setDrafts((current) => {
        const next = { ...current };
        const values = [...(current[selected.id] ?? originalValues)];
        values[index] = value;
        if (values.every((bound, position) => bound === originalValues[position])) {
          delete next[selected.id];
        } else {
          next[selected.id] = values;
        }
        return next;
      });
    },
    [selected],
  );

  const validCrop = useCallback(
    (region: RegionV2, bbox: Box) => {
      const originPage = document?.pages.find((item) => item.index === region.page_index);
      return (
        isBox(bbox) &&
        region.origin_ids.every((id) =>
          originPage?.detection.instances.some((origin) => origin.id === id && containsInk(bbox, toBox(origin.bbox))),
        )
      );
    },
    [document],
  );

  const checkedBounds = useCallback(
    (region: RegionV2): Box | undefined => {
      const values = drafts[region.id];
      if (!values) return toBox(region.bbox);
      const bbox = toBox(region.bbox).map((original, index) => {
        const percent = values[index]?.trim() ? Number(values[index]) : NaN;
        return percent === displayPercent(original) ? original : percent / 100;
      }) as Box;
      if (validCrop(region, bbox)) return bbox;

      if (pageIndex !== region.page_index) choosePage(region.page_index);
      setActive(region.id);
      setDraftError("Preencha os limites entre 0 e 100. A região precisa ter área e cruzar todas as origens associadas.");
      return undefined;
    },
    [choosePage, drafts, pageIndex, setActive, validCrop],
  );

  const applyCrop = useCallback(
    (bbox: Box) => {
      if (!selected || !validCrop(selected, bbox)) return false;
      const confirmed = selected.confirmed && bbox.every((value, index) => value === selected.bbox[index]);
      changeRegion(selected.id, { bbox, enabled: true, confirmed });
      setDrafts((current) => {
        const next = { ...current };
        delete next[selected.id];
        return next;
      });
      return true;
    },
    [changeRegion, selected, validCrop],
  );

  const adjust = useCallback(() => {
    if (!selected) return;
    const bbox = checkedBounds(selected);
    if (bbox) applyCrop(bbox);
  }, [applyCrop, checkedBounds, selected]);

  const split = useCallback(
    (direction: "horizontal" | "vertical") => {
      if (!selected || !page || drafts[selected.id]) return;
      const halves = cutRegionV2(selected, page, direction);
      if (halves.some((region) => region.origin_ids.length === 0)) {
        setDraftError("Cada metade precisa cruzar pelo menos uma detecção de origem.");
        return;
      }
      commitChange(regions.flatMap((region) => (region.id === selected.id ? halves : [region])));
      setMarked(new Set());
      setActive(halves[0].id);
    },
    [commitChange, drafts, page, regions, selected, setActive],
  );

  const merge = useCallback(() => {
    const parts = visible.filter((region) => marked.has(region.id));
    if (parts.length < 2 || parts.some((region) => Boolean(drafts[region.id]))) return;
    const joined = mergeRegionsV2(parts);
    commitChange(
      regions.flatMap((region) => {
        if (region.id === parts[0].id) return [joined];
        return marked.has(region.id) ? [] : [region];
      }),
    );
    setMarked(new Set());
    setActive(joined.id);
  }, [commitChange, drafts, marked, regions, setActive, visible]);

  const restoreSnapshot = useCallback(
    (snapshotRegions: RegionV2[]) => {
      commitChange(snapshotRegions);
      setMarked(new Set());
      setDrafts({});
      const firstPage = snapshotRegions[0]?.page_index ?? 0;
      setPageIndex(firstPage);
      setActive(snapshotRegions.find((r) => r.page_index === firstPage)?.id);
    },
    [commitChange, setActive],
  );

  const saveSelection = useCallback(
    async (overrideRegions?: RegionV2[]): Promise<SelectionV2 | undefined> => {
      if (!document || !serverSelection) return undefined;
      const targetRegions = overrideRegions ?? regions;
      if (!overrideRegions && !dirty && !pendingDrafts) return serverSelection;

      const draft = [];
      for (const region of targetRegions) {
        const bbox = overrideRegions ? toBox(region.bbox) : checkedBounds(region);
        if (!bbox) return undefined;
        const confirmed = region.confirmed && bbox.every((value, index) => value === region.bbox[index]);
        draft.push({
          page_index: region.page_index,
          bbox,
          origin_ids: region.origin_ids,
          enabled: region.enabled,
          background: region.background,
          confirmed,
        });
      }

      const next = await saveMutation.mutateAsync({
        expected_revision: serverSelection.revision,
        regions: draft,
      });
      syncedRevisionRef.current = next.revision;
      setRegions(next.regions);
      const byDraftId = new Map(targetRegions.map((region, index) => [region.id, next.regions[index]?.id]));
      setActiveState((current) => (current ? byDraftId.get(current) ?? current : undefined));
      setMarked(new Set());
      setDirty(false);
      setDrafts({});
      setDraftError("");
      return next;
    },
    [checkedBounds, dirty, document, pendingDrafts, regions, saveMutation, serverSelection],
  );

  return {
    regions,
    page,
    visible,
    selected,
    active,
    marked,
    enabledCount,
    sharedBackground,
    pendingChanges: dirty || pendingDrafts,
    savedRevision: serverSelection?.revision,
    tooManyRegions: enabledCount > MAX_JOB_REGIONS,
    mergeBlocked: Array.from(marked).some((id) => Boolean(drafts[id])),
    values: selected ? drafts[selected.id] ?? boundsValues(selected) : [],
    pendingBounds: Boolean(selected && drafts[selected.id]),
    canUndo: past.length > 0,
    canRedo: future.length > 0,
    draftError,
    isSaving: saveMutation.isPending,
    setDraftError,
    undo,
    redo,
    choosePage,
    setActive,
    toggleMerge,
    editBound,
    adjust,
    split,
    merge,
    applyCrop,
    restoreSnapshot,
    saveSelection,
    confirmCrop: () => selected && changeRegion(selected.id, { confirmed: true, enabled: true }),
    enable: (id: string, enabled: boolean) => changeRegion(id, { enabled }),
    changeBackground: (background: Background) => selected && changeRegion(selected.id, { background }),
    changeAllBackgrounds: (background: Background) =>
      commitChange(regions.map((region) => ({ ...region, background }))),
  };
}
