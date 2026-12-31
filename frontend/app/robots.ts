import type { MetadataRoute } from "next";

export const dynamic = "force-static";

const siteUrl = (process.env.NEXT_PUBLIC_SITE_URL ?? "https://vetoriza.app").replace(/\/$/, "");

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/termos", "/privacidade", "/licencas"],
        disallow: [
          "/app",
          "/mesa",
          "/entrar",
          "/cadastro",
          "/recuperar-senha",
          "/redefinir-senha",
          "/verificar-email",
          "/precos",
        ],
      },
    ],
    sitemap: `${siteUrl}/sitemap.xml`,
  };
}
