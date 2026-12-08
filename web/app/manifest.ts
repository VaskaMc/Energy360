import type { MetadataRoute } from "next";

// Static export: prerendered to out/manifest.webmanifest at build time.
// Installable on Android (Chrome) and iOS (Safari, Add to Home Screen): this manifest, the icons below and public/sw.js.
// Icons come from brand/app-icon (full-bleed night tile; maskable = buta inside the 80 % safe zone).
export const dynamic = "force-static";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Energy360",
    short_name: "Energy360",
    description: "Binanın saatlıq sayğac məlumatından görünməyən enerji itkisini tapır",
    lang: "az",
    dir: "ltr",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#08141a",
    theme_color: "#08141a",
    categories: ["business", "utilities", "productivity"],
    icons: [
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml" },
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icons/maskable-192.png", sizes: "192x192", type: "image/png", purpose: "maskable" },
      { src: "/icons/maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
    // Long-press on the home-screen icon (Android)
    shortcuts: [
      { name: "Tapıntılar", url: "/", icons: [{ src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }] },
      { name: "Portfel", url: "/portfolio/", icons: [{ src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }] },
      { name: "Köməkçi", short_name: "Köməkçi", url: "/assistant/", icons: [{ src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }] },
    ],
  };
}
