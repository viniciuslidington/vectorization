import type { Metadata } from "next";
import { landingCopy } from "../content/landing.pt-BR";
import { LandingPage } from "../features/landing/landing-page";

export const metadata: Metadata = {
  title: landingCopy.seo.title,
  description: landingCopy.seo.description,
  alternates: { canonical: "/" },
  openGraph: {
    title: landingCopy.seo.ogTitle,
    description: landingCopy.seo.ogDescription,
    locale: "pt_BR",
    type: "website",
    url: "/",
  },
  robots: { index: true, follow: true },
};

export default function Home() {
  return <LandingPage />;
}
