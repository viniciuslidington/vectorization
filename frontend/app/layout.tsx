import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import { MaterialProvider } from "./material-provider";
import "./globals.css";

export const metadata: Metadata = {
  title: "Logo Vectorization | Do arquivo ao vetor",
  description: "Separe logos de um PDF ou imagem, ajuste o fundo e exporte em SVG, PNG ou PDF vetorial.",
  openGraph: {
    title: "Logo Vectorization | Do arquivo ao vetor",
    description: "Separe logos de um arquivo e prepare cada marca para design ou impressão.",
    locale: "pt_BR",
    type: "website",
  },
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR" className={GeistSans.variable}><body>
    <MaterialProvider>{children}</MaterialProvider>
  </body></html>;
}
