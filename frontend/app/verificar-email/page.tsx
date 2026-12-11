import type { Metadata } from "next";
import { Suspense } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { AuthLayout } from "../../features/auth/auth-layout";
import { VerificarEmailView } from "../../features/auth/verificar-email-view";

export const metadata: Metadata = {
  title: authCopy.verifyEmail.metaTitle,
  robots: { index: false, follow: false },
};

export default function VerificarEmailPage() {
  return (
    <AuthLayout>
      <Suspense fallback={<p className="body-3" role="status">Carregando…</p>}>
        <VerificarEmailView />
      </Suspense>
    </AuthLayout>
  );
}
