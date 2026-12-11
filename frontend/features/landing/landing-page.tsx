"use client";

import Button from "@mui/material/Button";
import { ArrowRightIcon, ListIcon, PlusIcon, StackIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRef } from "react";
import { commonCopy } from "../../content/common.pt-BR";
import { landingCopy } from "../../content/landing.pt-BR";
import { useSectionScroll } from "./use-section-scroll";
import { VectorScene } from "./vector-scene";
import "./landing.css";

export function LandingPage() {
  const mobileMenu = useRef<HTMLDetailsElement>(null);
  const followSection = useSectionScroll();

  function closeMobileMenu() {
    if (mobileMenu.current) mobileMenu.current.open = false;
  }

  return (
    <div className="landing" onClick={followSection}>
      <a className="skip-link" href="#principal">
        {commonCopy.skipToContent}
      </a>

      <header className="landing-header">
        <nav className="landing-nav landing-width" aria-label={landingCopy.header.mainNavLabel}>
          <Link className="landing-brand" href="/" aria-current="page">
            <StackIcon size={18} aria-hidden="true" /> {commonCopy.brandName}
          </Link>
          <div className="landing-nav-actions">
            <div className="landing-nav-links">
              <a href="#como-funciona">{landingCopy.header.howItWorks}</a>
              <a href="#perguntas">{landingCopy.header.faq}</a>
            </div>
            <Button component={Link} href="/entrar" className="landing-sign-in">
              {landingCopy.header.signIn}
            </Button>
            <details className="landing-mobile-menu" ref={mobileMenu}>
              <summary aria-label={landingCopy.header.mobileMenuLabel}>
                <ListIcon size={18} aria-hidden="true" />
              </summary>
              <div className="landing-mobile-links">
                <a href="#como-funciona" onClick={closeMobileMenu}>
                  {landingCopy.header.howItWorks}
                </a>
                <a href="#perguntas" onClick={closeMobileMenu}>
                  {landingCopy.header.faq}
                </a>
              </div>
            </details>
          </div>
        </nav>
      </header>

      <main id="principal" tabIndex={-1}>
        <section className="landing-hero-region" aria-labelledby="landing-title">
          <div className="landing-hero landing-width">
            <div className="landing-hero-copy">
              <h1 id="landing-title">{landingCopy.hero.title}</h1>
              <p className="landing-intro">{landingCopy.hero.intro}</p>
              <Button component={Link} href="/cadastro" size="large" variant="contained">
                {landingCopy.hero.cta} <ArrowRightIcon size={18} aria-hidden="true" />
              </Button>
            </div>
            <VectorScene />
          </div>
        </section>

        <section className="landing-benefits landing-width" aria-label={landingCopy.benefitsAriaLabel}>
          {landingCopy.benefits.map(({ title, text }) => (
            <article key={title} className="landing-benefit">
              <h2 className="title-3">{title}</h2>
              <p className="caption-2">{text}</p>
            </article>
          ))}
        </section>

        <div className="landing-tagline landing-width">
          <h2 className="landing-heading-3">{landingCopy.tagline}</h2>
        </div>

        <section
          className="landing-steps landing-width"
          id="como-funciona"
          tabIndex={-1}
          aria-labelledby="steps-heading"
        >
          <h2 className="landing-heading-3" id="steps-heading">
            {landingCopy.steps.heading}
          </h2>
          <ol>
            {landingCopy.steps.items.map(({ title, text }) => (
              <li key={title}>
                <div>
                  <h3 className="title-3">{title}</h3>
                  <p className="body-3">{text}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section
          className="landing-faq landing-width"
          id="perguntas"
          tabIndex={-1}
          aria-labelledby="faq-heading"
        >
          <h2 className="landing-heading-3" id="faq-heading">
            {landingCopy.faq.heading}
          </h2>
          <div>
            {landingCopy.faq.items.map(({ id, question, answer }) => (
              <details key={id} id={id} tabIndex={-1}>
                <summary className="title-3">
                  {question}
                  <PlusIcon size={19} aria-hidden="true" />
                </summary>
                <p className="body-3">{answer}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="landing-final landing-width" aria-labelledby="final-heading">
          <h2 id="final-heading" className="landing-heading-3">
            {landingCopy.finalCta.heading}
          </h2>
          <Button component={Link} href="/cadastro" size="large" variant="contained">
            {landingCopy.finalCta.cta} <ArrowRightIcon size={18} aria-hidden="true" />
          </Button>
        </section>
      </main>

      <footer className="landing-footer landing-width">
        <Link className="landing-brand" href="/">
          <StackIcon size={18} aria-hidden="true" /> {commonCopy.brandName}
        </Link>
        <div className="landing-footer-links">
          <Link href="/termos">{commonCopy.footer.terms}</Link>
          <Link href="/privacidade">{commonCopy.footer.privacy}</Link>
          <Link href="/licencas">{commonCopy.footer.licenses}</Link>
        </div>
      </footer>
    </div>
  );
}
