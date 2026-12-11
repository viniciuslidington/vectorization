import type { Metadata } from "next";
import { authCopy } from "../../content/auth.pt-BR";
import { AuthLayout } from "../../features/auth/auth-layout";
import { RecuperarForm } from "../../features/auth/recuperar-form";

export const metadata: Metadata = {
  title: authCopy.forgot.metaTitle,
  robots: { index: false, follow: false },
};

export default function RecuperarSenhaPage() {
  return (
    <AuthLayout>
      <RecuperarForm />
    </AuthLayout>
  );
}
