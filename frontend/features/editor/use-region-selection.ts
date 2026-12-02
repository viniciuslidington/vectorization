import { useState } from "react";
import { body, json } from "../../lib/api";
import type { Background, Box, DocumentView, Region, Selection } from "../../lib/api";
import { containsInk, cutRegion, displayPercent, isBox, mergeRegions } from "./regions";

export const MAX_JOB_REGIONS = 64;

function boundsValues(region: Region) {
  return region.bbox.map((value) => String(displayPercent(value)));
}

export function useRegionSelection(document: DocumentView | null, token: string | null, setError: (message: string) => void) {
  const [saved, setSaved] = useState<Selection | null>(null);
  const [regions, setRegions] = useState<Region[]>([]);
  const [pageIndex, setPageIndex] = useState(0);
  const [active, setActive] = useState<string>();
  const [marked, setMarked] = useState(() => new Set<string>());
  const [dirty, setDirty] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string[]>>({});

  const page = document?.pages.find((item) => item.index === pageIndex);
  const visible = regions.filter((region) => region.page_index === pageIndex);
  const selected = visible.find((region) => region.id === active);
  const enabledCount = regions.filter((region) => region.enabled).length;
  const firstBackground = regions[0]?.background;
  const sharedBackground = regions.every((region) => region.background === firstBackground)
    ? firstBackground : undefined;
  const pendingDrafts = Object.keys(drafts).length > 0;

  function loadSelection(nextDocument: DocumentView | null) {
    const firstPage = nextDocument?.pages[0]?.index ?? 0;
    const next = nextDocument?.selection ?? null;
    setSaved(next);
    setRegions(next?.regions ?? []);
    setPageIndex(firstPage);
    setActive(next?.regions.find((region) => region.page_index === firstPage)?.id);
    setMarked(new Set());
    setDrafts({});
    setDirty(false);
  }

  function toggleMerge(id: string, checked: boolean) {
    setMarked((current) => {
      const next = new Set(current);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function change(next: Region[]) {
    setRegions(next);
    setDirty(true);
    setError("");
  }

  function changeRegion(id: string, fields: Partial<Region>) {
    change(regions.map((region) => region.id === id ? { ...region, ...fields } : region));
  }

  function choosePage(index: number) {
    setPageIndex(index);
    setMarked(new Set());
    setActive(regions.find((region) => region.page_index === index)?.id);
  }

  function editBound(index: number, value: string) {
    if (!selected) return;
    const originalValues = boundsValues(selected);
    setDrafts((current) => {
      const next = { ...current };
      const values = [...(current[selected.id] ?? originalValues)];
      values[index] = value;
      if (values.every((bound, position) => bound === originalValues[position])) delete next[selected.id];
      else next[selected.id] = values;
      return next;
    });
  }

  function checkedBounds(region: Region): Box | undefined {
    const values = drafts[region.id];
    if (!values) return region.bbox;
    const bbox = region.bbox.map((original, index) => {
      const percent = values[index].trim() ? Number(values[index]) : NaN;
      return percent === displayPercent(original) ? original : percent / 100;
    }) as Box;
    if (validCrop(region, bbox)) return bbox;

    if (pageIndex !== region.page_index) choosePage(region.page_index);
    setActive(region.id);
    setError("Preencha os limites entre 0 e 100. A região precisa ter área e cruzar todas as origens associadas.");
  }

  function validCrop(region: Region, bbox: Box) {
    const originPage = document?.pages.find((item) => item.index === region.page_index);
    return isBox(bbox) && region.origin_ids.every((id) => originPage?.detection.instances.some(
      (origin) => origin.id === id && containsInk(bbox, origin.bbox),
    ));
  }

  function applyCrop(bbox: Box) {
    if (!selected || !validCrop(selected, bbox)) return false;
    const confirmed = selected.confirmed && bbox.every((value, index) => value === selected.bbox[index]);
    changeRegion(selected.id, { bbox, enabled: true, confirmed });
    setDrafts((current) => {
      const next = { ...current };
      delete next[selected.id];
      return next;
    });
    return true;
  }

  function adjust() {
    if (!selected) return;
    const bbox = checkedBounds(selected);
    if (bbox) applyCrop(bbox);
  }

  function split(direction: "horizontal" | "vertical") {
    if (!selected || !page || drafts[selected.id]) return;
    const halves = cutRegion(selected, page, direction);
    if (halves.some((region) => !region.origin_ids.length)) {
      setError("Cada metade precisa cruzar pelo menos uma detecção de origem.");
      return;
    }
    change(regions.flatMap((region) => region.id === selected.id ? halves : [region]));
    setMarked(new Set());
    setActive(halves[0].id);
  }

  function merge() {
    const parts = visible.filter((region) => marked.has(region.id));
    if (parts.length < 2 || parts.some((region) => drafts[region.id])) return;
    const joined = mergeRegions(parts);
    change(regions.flatMap((region) => {
      if (region.id === parts[0].id) return [joined];
      return marked.has(region.id) ? [] : [region];
    }));
    setMarked(new Set());
    setActive(joined.id);
  }

  async function saveSelection() {
    if (!document || !token || !saved) return;
    if (!dirty && !pendingDrafts) return saved;
    const draft = [];
    for (const region of regions) {
      const bbox = checkedBounds(region);
      if (!bbox) return;
      const { page_index, origin_ids, enabled, background } = region;
      const confirmed = region.confirmed && bbox.every((value, index) => value === region.bbox[index]);
      draft.push({ page_index, bbox, origin_ids, enabled, background, confirmed });
    }
    const next = await json<Selection>(`/v1/documents/${document.id}/selection`, token,
      body({ expected_revision: saved.revision, regions: draft }, "PUT"));
    setSaved(next);
    setRegions(next.regions);
    const byDraftId = new Map(regions.map((region, index) => [region.id, next.regions[index].id]));
    setActive((current) => current ? byDraftId.get(current) : undefined);
    setMarked(new Set());
    setDirty(false);
    setDrafts({});
    return next;
  }

  return {
    page, visible, selected, active, marked, enabledCount, sharedBackground, pendingChanges: dirty || pendingDrafts,
    savedRevision: saved?.revision,
    tooManyRegions: enabledCount > MAX_JOB_REGIONS,
    mergeBlocked: Array.from(marked).some((id) => Boolean(drafts[id])),
    values: selected ? drafts[selected.id] ?? boundsValues(selected) : [],
    pendingBounds: Boolean(selected && drafts[selected.id]),
    loadSelection, saveSelection, choosePage, setActive, toggleMerge, editBound, adjust, split, merge,
    applyCrop,
    confirmCrop: () => selected && changeRegion(selected.id, { confirmed: true, enabled: true }),
    enable: (id: string, enabled: boolean) => changeRegion(id, { enabled }),
    changeBackground: (background: Background) => selected && changeRegion(selected.id, { background }),
    changeAllBackgrounds: (background: Background) => change(regions.map((region) => ({ ...region, background }))),
  };
}
