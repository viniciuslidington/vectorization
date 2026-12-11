import { ArrowLeftIcon, StackIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import type { ReactNode } from "react";
import { authCopy } from "../../content/auth.pt-BR";
import { commonCopy } from "../../content/common.pt-BR";
import "./auth.css";

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth-page">
      <a className="ui-skip-link" href="#auth-main">
        {commonCopy.skipToContent}
      </a>

      <header className="auth-header">
        <Link className="auth-brand" href="/">
          <StackIcon size={18} aria-hidden="true" /> {commonCopy.brandName}
        </Link>
        <Link href="/" className="caption-1" style={{ display: "inline-flex", alignItems: "center", gap: "0.375rem", textDecoration: "none" }}>
          <ArrowLeftIcon size={15} aria-hidden="true" />
          {authCopy.backToHome}
        </Link>
      </header>

      <main id="auth-main" className="auth-main" tabIndex={-1}>
        <section className="auth-card">{children}</section>
      </main>

      <footer className="auth-footer">
        <span>{commonCopy.brandName}</span>
        <div className="auth-footer-links">
          <Link href="/termos">{commonCopy.footer.terms}</Link>
          <Link href="/privacidade">{commonCopy.footer.privacy}</Link>
          <Link href="/licencas">{commonCopy.footer.licenses}</Link>
        </div>
      </footer>
    </div>
  );
}
