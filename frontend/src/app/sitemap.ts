import type { MetadataRoute } from "next";

export const dynamic = "force-static";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://axiara-workspace.pages.dev";

export default function sitemap(): MetadataRoute.Sitemap {
  const lastModified = new Date("2026-12-31");
  return [
    { url: `${SITE_URL}/`, lastModified, changeFrequency: "weekly", priority: 1.0 },
    { url: `${SITE_URL}/legal/privacy`, lastModified, changeFrequency: "monthly", priority: 0.4 },
    { url: `${SITE_URL}/legal/terms`, lastModified, changeFrequency: "monthly", priority: 0.4 },
  ];
}
