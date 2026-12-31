import type { NextConfig } from "next";

const backendOrigin = process.env.AXIARA_BACKEND_URL || "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  ...(process.env.CF_PAGES_BUILD === "1" ? { output: "export" as const, images: { unoptimized: true } } : {}),
  ...(process.env.CF_PAGES_BUILD === "1" ? { env: { NEXT_PUBLIC_AXIARA_AUTH_MODE: "better-auth" } } : {}),
  reactStrictMode: true,
  poweredByHeader: false,
  ...(process.env.CF_PAGES_BUILD === "1" ? {} : { async rewrites() {
    return [
      {
        source: "/api/backend/:path*",
        destination: `${backendOrigin}/:path*`,
      },
    ];
  } }),
};

export default nextConfig;
