import type { Metadata } from "next";
import { Suspense } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { AuthLayout } from "../../features/auth/auth-layout";
import { EntrarForm } from "../../features/auth/entrar-form";

export const metadata: Metadata = {
  title: authCopy.login.metaTitle,
  robots: { index: false, follow: false },
};

export default function EntrarPage() {
  return (
    <AuthLayout>
      <Suspense fallback={<p className="body-3" role="status">Carregando…</p>}>
        <EntrarForm />
      </Suspense>
    </AuthLayout>
  );
}
