import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import { MaterialProvider } from "./material-provider";
import "./globals.css";

export const metadata: Metadata = {
  title: "Mesa de vetorização | Logo Vectorization",
  description: "Revise regiões detectadas e exporte logos em SVG, PNG ou PDF vetorial.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR" className={GeistSans.variable}><body>
    <MaterialProvider>{children}</MaterialProvider>
  </body></html>;
}
