import type { NextConfig } from "next";

// Static export: `next build` writes plain files to out/, which FastAPI serves at "/".
// No Node server in production, so the app also runs offline on a laptop with one uvicorn command.
// One id per build (the commit in CI, otherwise the build time): the service worker's cache is named after it,
// so after a deploy the installed app drops the old build's files (components/ServiceWorker.tsx, public/sw.js).
const BUILD_ID = process.env.GITHUB_SHA?.slice(0, 12) || Date.now().toString(36);

const nextConfig: NextConfig = {
  output: "export",
  env: { NEXT_PUBLIC_BUILD_ID: BUILD_ID },
  trailingSlash: true,
  images: { unoptimized: true },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
