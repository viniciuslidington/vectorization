import type { Metadata } from "next";
import { Suspense } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { AuthLayout } from "../../features/auth/auth-layout";
import { CadastroForm } from "../../features/auth/cadastro-form";

export const metadata: Metadata = {
  title: authCopy.signup.metaTitle,
  robots: { index: false, follow: false },
};

export default function CadastroPage() {
  return (
    <AuthLayout>
      <Suspense fallback={<p className="body-3" role="status">Carregando…</p>}>
        <CadastroForm />
      </Suspense>
    </AuthLayout>
  );
}
