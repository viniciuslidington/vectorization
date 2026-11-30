import type { Metadata } from "next";
import { EditorAccess } from "../../features/auth/editor-access";

export const metadata: Metadata = { title: "Mesa de vetorização | Logo Vectorization" };

export default function EditorPage() {
  return <EditorAccess />;
}
