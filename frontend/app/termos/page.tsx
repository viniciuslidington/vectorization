import type { Metadata } from "next";
import { legalCopy } from "../../content/legal.pt-BR";
import { PublicPageLayout } from "../../features/public/public-page-layout";

export const metadata: Metadata = {
  title: legalCopy.terms.metaTitle,
  alternates: { canonical: "/termos" },
  robots: { index: true, follow: true },
};

export default function TermsPage() {
  return (
    <PublicPageLayout>
      <article className="public-card">
        <header className="public-section">
          <h1 className="heading-3">{legalCopy.terms.title}</h1>
          <p className="caption-2">{legalCopy.terms.updatedAt}</p>
          <p className="body-3">{legalCopy.terms.intro}</p>
        </header>
        {legalCopy.terms.sections.map((section) => (
          <section key={section.heading} className="public-section">
            <h2 className="title-3">{section.heading}</h2>
            <p className="body-3">{section.body}</p>
          </section>
        ))}
      </article>
    </PublicPageLayout>
  );
}
