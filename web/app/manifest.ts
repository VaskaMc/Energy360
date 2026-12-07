import type { MetadataRoute } from "next";

// Static export: prerendered to out/manifest.webmanifest at build time.
export const dynamic = "force-static";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Energy360",
    short_name: "Energy360",
    description: "Binanın saatlıq sayğac məlumatından görünməyən enerji itkisini tapır",
    lang: "az",
    start_url: "/",
    display: "standalone",
    background_color: "#08141a",
    theme_color: "#08141a",
    icons: [
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml" },
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
