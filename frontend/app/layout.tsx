import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import { landingCopy } from "../content/landing.pt-BR";
import { MaterialProvider } from "./material-provider";
import "./globals.css";

const siteUrl = process.env.NEXT_PUBLIC_SITE_URL ?? "https://vetoriza.app";

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: landingCopy.seo.title,
  description: landingCopy.seo.description,
  openGraph: {
    title: landingCopy.seo.ogTitle,
    description: landingCopy.seo.ogDescription,
    siteName: "Logo Vectorization",
    locale: "pt_BR",
    type: "website",
    url: "/",
  },
  twitter: {
    card: "summary_large_image",
    title: landingCopy.seo.ogTitle,
    description: landingCopy.seo.ogDescription,
  },
  robots: { index: true, follow: true },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="pt-BR" className={GeistSans.variable}>
      <body>
        <MaterialProvider>{children}</MaterialProvider>
      </body>
    </html>
  );
}
