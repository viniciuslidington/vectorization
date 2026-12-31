"use client";

import { useSyncExternalStore } from "react";

export const PROJECT_DELETION_DELAY_MS = 10_000;

// Kept outside React so leaving the page neither cancels a deletion that was already
// announced nor breaks its undo action, which lives in the root toast.
const pending = new Map<string, { timer: ReturnType<typeof setTimeout>; commit: () => void }>();
const listeners = new Set<() => void>();
const none: ReadonlySet<string> = new Set();
let hidden: ReadonlySet<string> = none;

function setHidden(projectId: string, value: boolean): void {
  const next = new Set(hidden);
  if (value) next.add(projectId);
  else next.delete(projectId);
  hidden = next;
  for (const listener of listeners) listener();
}

function commitAll(): void {
  for (const { commit } of [...pending.values()]) commit();
}

/** Hides the project now and calls `remove` after the undo window, or when the tab closes. */
export function scheduleProjectDeletion(
  projectId: string,
  remove: () => Promise<void>,
  onError: (cause: unknown) => void,
): void {
  const commit = () => {
    const entry = pending.get(projectId);
    if (!entry) return;
    clearTimeout(entry.timer);
    pending.delete(projectId);
    remove().catch((cause: unknown) => {
      setHidden(projectId, false);
      onError(cause);
    });
  };
  clearTimeout(pending.get(projectId)?.timer);
  pending.set(projectId, { timer: setTimeout(commit, PROJECT_DELETION_DELAY_MS), commit });
  setHidden(projectId, true);
  window.addEventListener("pagehide", commitAll);
}

/** Returns false when the deletion was already sent. */
export function undoProjectDeletion(projectId: string): boolean {
  const entry = pending.get(projectId);
  if (!entry) return false;
  clearTimeout(entry.timer);
  pending.delete(projectId);
  setHidden(projectId, false);
  return true;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Projects deleted in this tab, to leave out of lists that may still contain them. */
export function useDeletedProjectIds(): ReadonlySet<string> {
  return useSyncExternalStore(subscribe, () => hidden, () => none);
}
