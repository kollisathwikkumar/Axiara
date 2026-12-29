"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { BrandMark } from "@/components/BrandMark";

/**
 * Fixed Launch Page header that stays hidden during the full-screen IrisScroll opening
 * and gradient horizon, then glides smoothly over the unified warm cloud-ivory canvas.
 */
export function RevealHeader() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const update = () => {
      const overview = document.getElementById("overview");
      if (overview) {
        setVisible(overview.getBoundingClientRect().top <= 12);
      } else {
        setVisible(window.scrollY >= window.innerHeight * 2.3);
      }
    };
    update();
    window.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => {
      window.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
    };
  }, []);

  return (
    <header
      aria-hidden={!visible}
      className={`fixed inset-x-0 top-0 z-40 border-b border-[var(--line)]/60 bg-[var(--bg)]/82 text-[var(--ink)] backdrop-blur-md transition-[opacity,transform] duration-300 ease-out ${
        visible
          ? "pointer-events-auto translate-y-0 opacity-100"
          : "pointer-events-none -translate-y-full opacity-0"
      }`}
    >
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3.5">
        <Link
          href="/"
          tabIndex={visible ? 0 : -1}
          className="inline-flex items-center gap-2 text-[15px] font-medium tracking-tight"
        >
          <BrandMark size={18} />
          <span>Axiara</span>
        </Link>

        <nav
          className="hidden items-center gap-7 text-sm text-[var(--ink-muted)] md:flex"
          aria-label="Landing"
        >
          <a href="#overview" tabIndex={visible ? 0 : -1} className="transition-colors hover:text-[var(--ink)]">
            Overview
          </a>
          <a href="#how-it-works" tabIndex={visible ? 0 : -1} className="transition-colors hover:text-[var(--ink)]">
            How it works
          </a>
          <a href="#architecture" tabIndex={visible ? 0 : -1} className="transition-colors hover:text-[var(--ink)]">
            Architecture
          </a>
        </nav>

        <Link
          href="/ask"
          tabIndex={visible ? 0 : -1}
          className="btn-press inline-flex h-8.5 items-center gap-1.5 rounded-full bg-[var(--ink)] px-4 text-xs font-medium text-white hover:bg-[var(--ink-hover)]"
        >
          Open Axiara
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
      </div>
    </header>
  );
}
