import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Advanced Verification",
  robots: { index: false, follow: false },
};

export default function NewVerificationLayout({ children }: { children: ReactNode }) {
  return children;
}
