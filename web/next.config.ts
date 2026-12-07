import type { NextConfig } from "next";

// Static export: `next build` writes plain files to out/, which FastAPI serves at "/".
// No Node server in production, so the app also runs offline on a laptop with one uvicorn command.
const nextConfig: NextConfig = {
  output: "export",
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
