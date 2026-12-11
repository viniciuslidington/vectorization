export type EditorStep = "upload" | "inspecting" | "editing" | "processing" | "results";

export type EditorUiState = {
  viewResults: boolean;
  showOriginals: boolean;
  shortcutsOpen: boolean;
  historyOpen: boolean;
  surface: "checker" | "light" | "dark";
};

export type EditorAction =
  | { type: "SHOW_RESULTS" }
  | { type: "SHOW_EDITING" }
  | { type: "SET_ORIGINALS"; value: boolean }
  | { type: "SET_SHORTCUTS"; open: boolean }
  | { type: "SET_HISTORY"; open: boolean }
  | { type: "SET_SURFACE"; surface: "checker" | "light" | "dark" };

export const initialEditorUiState: EditorUiState = {
  viewResults: false,
  showOriginals: true,
  shortcutsOpen: false,
  historyOpen: false,
  surface: "checker",
};

export function editorUiReducer(state: EditorUiState, action: EditorAction): EditorUiState {
  switch (action.type) {
    case "SHOW_RESULTS":
      return { ...state, viewResults: true };
    case "SHOW_EDITING":
      return { ...state, viewResults: false };
    case "SET_ORIGINALS":
      return { ...state, showOriginals: action.value };
    case "SET_SHORTCUTS":
      return { ...state, shortcutsOpen: action.open };
    case "SET_HISTORY":
      return { ...state, historyOpen: action.open };
    case "SET_SURFACE":
      return { ...state, surface: action.surface };
    default:
      return state;
  }
}

export function deriveEditorStep(params: {
  hasDocument: boolean;
  documentStatus?: string;
  jobStatus?: string;
  viewResults: boolean;
}): EditorStep {
  if (!params.hasDocument) return "upload";
  if (params.documentStatus === "inspecting") return "inspecting";
  if (params.jobStatus === "queued" || params.jobStatus === "running") return "processing";
  if (
    params.viewResults &&
    (params.jobStatus === "completed" || params.jobStatus === "partial" || params.jobStatus === "failed" || params.jobStatus === "cancelled")
  ) {
    return "results";
  }
  return "editing";
}
