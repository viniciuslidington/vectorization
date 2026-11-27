import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import "./workbench.css";

export const metadata: Metadata = {
  title: "Mesa de vetorização | Logo Vectorization",
  description: "Revise regiões detectadas e exporte logos como SVG.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR" className={GeistSans.variable}><body>{children}</body></html>;
}
