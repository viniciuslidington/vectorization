"use client";

import { Suspense } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { EditorPage } from "../../../features/editor/editor-page";

export default function AppEditorPage() {
  return (
    <Suspense fallback={<p className="body-3" role="status">{appCopy.sessionLoading}</p>}>
      <EditorPage />
    </Suspense>
  );
}
