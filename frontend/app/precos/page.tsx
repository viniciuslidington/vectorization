import type { Metadata } from "next";
import { legalCopy } from "../../content/legal.pt-BR";
import { PublicCtaLink, PublicPageLayout } from "../../features/public/public-page-layout";

export const metadata: Metadata = {
  title: legalCopy.pricing.metaTitle,
  robots: { index: false, follow: false },
};

export default function PricingPage() {
  return (
    <PublicPageLayout>
      <section className="public-card" aria-labelledby="pricing-heading">
        <header className="public-section">
          <h1 id="pricing-heading" className="heading-3">
            {legalCopy.pricing.title}
          </h1>
          <p className="body-3">{legalCopy.pricing.subtitle}</p>
        </header>

        <article className="public-license-item" style={{ gap: "0.75rem", padding: "1.5rem" }}>
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "0.5rem" }}>
            <h2 className="heading-5">{legalCopy.pricing.freePlan.name}</h2>
            <span className="title-3">{legalCopy.pricing.freePlan.price}</span>
          </div>
          <ul className="public-list">
            {legalCopy.pricing.freePlan.features.map((feature) => (
              <li key={feature}>{feature}</li>
            ))}
          </ul>
          <div style={{ paddingTop: "0.5rem" }}>
            <PublicCtaLink href="/cadastro">
              {legalCopy.pricing.freePlan.cta}
            </PublicCtaLink>
          </div>
        </article>

        <article className="public-license-item" style={{ padding: "1.5rem" }}>
          <h2 className="title-3">{legalCopy.pricing.proPlaceholder.name}</h2>
          <p className="body-3">{legalCopy.pricing.proPlaceholder.description}</p>
        </article>
      </section>
    </PublicPageLayout>
  );
}
