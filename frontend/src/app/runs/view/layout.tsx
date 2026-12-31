import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Verification Run",
  robots: { index: false, follow: false },
};

export default function RunViewLayout({ children }: { children: ReactNode }) {
  return children;
}
