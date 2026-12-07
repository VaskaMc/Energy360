import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";
import { AppProvider } from "@/lib/store";
import { TopBar } from "@/components/TopBar";

// IBM Plex is bundled (OFL): works offline and covers Azerbaijani letters (ə, ğ, ı, ş).
const plex = localFont({
  variable: "--font-plex",
  display: "swap",
  src: [
    { path: "./fonts/ibm-plex-sans-latin-400-normal.woff2", weight: "400" },
    { path: "./fonts/ibm-plex-sans-latin-ext-400-normal.woff2", weight: "400" },
    { path: "./fonts/ibm-plex-sans-latin-500-normal.woff2", weight: "500" },
    { path: "./fonts/ibm-plex-sans-latin-ext-500-normal.woff2", weight: "500" },
    { path: "./fonts/ibm-plex-sans-latin-600-normal.woff2", weight: "600" },
    { path: "./fonts/ibm-plex-sans-latin-ext-600-normal.woff2", weight: "600" },
  ],
});

const plexMono = localFont({
  variable: "--font-plex-mono",
  display: "swap",
  src: [
    { path: "./fonts/ibm-plex-mono-latin-400-normal.woff2", weight: "400" },
    { path: "./fonts/ibm-plex-mono-latin-ext-400-normal.woff2", weight: "400" },
  ],
});

export const metadata: Metadata = {
  title: "Energy360",
  description: "Binanın saatlıq sayğac məlumatından enerji itkilərinin tapılması, proqnozu və qənaətin yoxlanması",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="az" className={`${plex.variable} ${plexMono.variable} antialiased`}>
      <body className="min-h-screen">
        <AppProvider>
          <TopBar />
          <main className="mx-auto w-full max-w-[1280px] px-6 pb-24 pt-6">{children}</main>
        </AppProvider>
      </body>
    </html>
  );
}
