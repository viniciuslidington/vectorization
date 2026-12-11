"use client";

import Button from "@mui/material/Button";
import { StackIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import type { ReactNode } from "react";
import { commonCopy } from "../../content/common.pt-BR";
import { landingCopy } from "../../content/landing.pt-BR";
import "./public.css";

export function PublicCtaLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Button component={Link} href={href} variant="contained">
      {children}
    </Button>
  );
}

export function PublicPageLayout({ children }: { children: ReactNode }) {
  return (
    <div className="public-page">
      <a className="ui-skip-link" href="#conteudo-publico">
        {commonCopy.skipToContent}
      </a>

      <header className="public-header">
        <nav className="public-nav public-width" aria-label={landingCopy.header.mainNavLabel}>
          <Link className="public-brand" href="/">
            <StackIcon size={18} aria-hidden="true" /> {commonCopy.brandName}
          </Link>
          <div className="public-actions">
            <Button component={Link} href="/entrar" color="inherit">
              {landingCopy.header.signIn}
            </Button>
            <Button component={Link} href="/cadastro" variant="contained" size="small">
              {landingCopy.header.getStarted}
            </Button>
          </div>
        </nav>
      </header>

      <main id="conteudo-publico" className="public-main" tabIndex={-1}>
        {children}
      </main>

      <footer className="public-footer public-width">
        <Link className="public-brand" href="/">
          <StackIcon size={18} aria-hidden="true" /> {commonCopy.brandName}
        </Link>
        <div className="public-footer-links">
          <Link href="/termos">{commonCopy.footer.terms}</Link>
          <Link href="/privacidade">{commonCopy.footer.privacy}</Link>
          <Link href="/licencas">{commonCopy.footer.licenses}</Link>
        </div>
      </footer>
    </div>
  );
}
