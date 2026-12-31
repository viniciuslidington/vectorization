import type { Metadata } from "next";
import { Suspense } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { AuthLayout } from "../../features/auth/auth-layout";
import { RedefinirForm } from "../../features/auth/redefinir-form";

export const metadata: Metadata = {
  title: authCopy.reset.metaTitle,
  robots: { index: false, follow: false },
};

export default function RedefinirSenhaPage() {
  return (
    <AuthLayout>
      <Suspense fallback={<p className="body-3" role="status">Carregando…</p>}>
        <RedefinirForm />
      </Suspense>
    </AuthLayout>
  );
}
