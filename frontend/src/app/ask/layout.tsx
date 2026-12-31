import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Ask Workspace",
  robots: { index: false, follow: false },
};

export default function AskLayout({ children }: { children: ReactNode }) {
  return children;
}
