"use client";

import { useCallback, useEffect, useState } from "react";

export type EditorMode = "simple" | "advanced";

const EDITOR_MODE_KEY = "vetoriza:editor-mode";

export function readEditorMode(): EditorMode {
  if (typeof window === "undefined") return "simple";
  try {
    const raw = window.localStorage.getItem(EDITOR_MODE_KEY);
    return raw === "advanced" ? "advanced" : "simple";
  } catch {
    return "simple";
  }
}

export function useEditorMode() {
  const [mode, setModeState] = useState<EditorMode>("simple");

  useEffect(() => {
    setModeState(readEditorMode());
  }, []);

  const setMode = useCallback((next: EditorMode) => {
    setModeState(next);
    try {
      window.localStorage.setItem(EDITOR_MODE_KEY, next);
    } catch {
      // Ignore storage errors in restricted contexts.
    }
  }, []);

  return { mode, isAdvanced: mode === "advanced", setMode };
}
