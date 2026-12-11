import type { Metadata } from "next";
import { legalCopy } from "../../content/legal.pt-BR";
import { PublicPageLayout } from "../../features/public/public-page-layout";

export const metadata: Metadata = {
  title: legalCopy.licenses.metaTitle,
  alternates: { canonical: "/licencas" },
  robots: { index: true, follow: true },
};

export default function LicensesPage() {
  return (
    <PublicPageLayout>
      <article className="public-card">
        <header className="public-section">
          <h1 className="heading-3">{legalCopy.licenses.title}</h1>
          <p className="body-3">{legalCopy.licenses.intro}</p>
        </header>
        <ul className="public-license-list">
          {legalCopy.licenses.items.map((item) => (
            <li key={item.name} className="public-license-item">
              <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "0.5rem" }}>
                <h2 className="title-3">{item.name}</h2>
                <span className="caption-1">{item.license}</span>
              </div>
              <p className="caption-2">{item.role}</p>
            </li>
          ))}
        </ul>
      </article>
    </PublicPageLayout>
  );
}
