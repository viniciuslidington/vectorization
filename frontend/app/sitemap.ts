import type { MetadataRoute } from "next";

export const dynamic = "force-static";

const siteUrl = (process.env.NEXT_PUBLIC_SITE_URL ?? "https://vetoriza.app").replace(/\/$/, "");

export default function sitemap(): MetadataRoute.Sitemap {
  const lastModified = new Date("2026-12-11T00:00:00.000Z");
  return [
    { url: `${siteUrl}/`, lastModified, changeFrequency: "weekly", priority: 1.0 },
    { url: `${siteUrl}/termos`, lastModified, changeFrequency: "monthly", priority: 0.4 },
    { url: `${siteUrl}/privacidade`, lastModified, changeFrequency: "monthly", priority: 0.4 },
    { url: `${siteUrl}/licencas`, lastModified, changeFrequency: "monthly", priority: 0.3 },
  ];
}
