import type { NextConfig } from "next";

const BACKEND = process.env.RECAST_BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  devIndicators: false,
  // hosted showcase flag for the browser (studio replays renders instead of calling the backend)
  env: { NEXT_PUBLIC_RECAST_SHOWCASE: process.env.RECAST_SHOWCASE === "1" ? "1" : "" },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // FastAPI backend (see docs/CONTRACT.md): API + project files
  rewrites() {
    // hosted showcase: API answers come from the captured snapshot, media from public/files
    if (process.env.RECAST_SHOWCASE === "1") return [{ source: "/api/:path*", destination: "/showcase-api/:path*" }];
    return [
      { source: "/api/:path*", destination: `${BACKEND}/api/:path*` },
      { source: "/files/:path*", destination: `${BACKEND}/files/:path*` },
    ];
  },
};

export default nextConfig;
