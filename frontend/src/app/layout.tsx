import type { Metadata } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";

import { Providers } from "@/components/Providers";
import { AuthGate } from "@/components/AuthGate";
import "./globals.css";

const inter = localFont({
  src: "../../node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-inter",
  display: "swap",
});

const jetbrainsMono = localFont({
  src: "../../node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2",
  weight: "100 800",
  variable: "--font-jetbrains-mono",
  display: "swap",
});

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://axiara-workspace.pages.dev";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: "Axiara — Evidence-First Verification Workspace",
    template: "%s | Axiara",
  },
  description:
    "Independent formal algebra and SQL verification backed by Axiara Reason, Axiara Verify, Axiara Trace, and Axiara Shield.",
  openGraph: {
    type: "website",
    siteName: "Axiara",
    title: "Axiara — Evidence-First Verification Workspace",
    description:
      "Independent formal algebra and read-only SQL verification over pinned dataset snapshots.",
    url: "/",
    images: [
      {
        url: "/axiara-hero.jpg",
        width: 1600,
        height: 900,
        alt: "Axiara — Proof, Brought Into Focus",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Axiara — Evidence-First Verification Workspace",
    description:
      "Independent formal algebra and read-only SQL verification over pinned dataset snapshots.",
    images: ["/axiara-hero.jpg"],
  },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${jetbrainsMono.variable}`}>
      <body className="flex min-h-screen flex-col antialiased">
        <Providers><AuthGate>{children}</AuthGate></Providers>
      </body>
    </html>
  );
}
