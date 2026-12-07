import type { Metadata, Viewport } from "next";
import { League_Spartan } from "next/font/google";
import "./globals.css";
import { AppProvider } from "@/lib/store";
import { TopBar } from "@/components/TopBar";
import { PageFade } from "@/components/Motion";

// League Spartan: geometric (Futura family) with every Azerbaijani letter (ə Ə ğ ş ı), checked glyph by glyph.
// next/font downloads it at build time and serves it from our own files, so the app still works offline.
const spartan = League_Spartan({
  variable: "--font-spartan",
  subsets: ["latin", "latin-ext"],
  weight: ["200", "300", "400", "500", "600"],
  display: "swap",
});

const SITE = "https://energy360.artoghrul.com";
const TITLE = "Energy360";
const DESCRIPTION =
  "Binanın saatlıq sayğac məlumatından görünməyən enerji itkisini tapır, izah edir, əvvəlcədən xəbər verir və qənaəti sübut edir";

// Icons, the Apple icon and the Open Graph / Twitter images are files in app/ (favicon.ico, icon.svg, apple-icon.png,
// opengraph-image.png, twitter-image.png); Next adds their tags. Source of all of them: brand/ at the repo root.
export const metadata: Metadata = {
  metadataBase: new URL(SITE),
  title: TITLE,
  description: DESCRIPTION,
  applicationName: TITLE,
  openGraph: {
    type: "website",
    url: SITE,
    siteName: TITLE,
    locale: "az_AZ",
    title: "Energy360 · Görünməyən itkini tapın",
    description: DESCRIPTION,
  },
  twitter: {
    card: "summary_large_image",
    title: "Energy360 · Görünməyən itkini tapın",
    description: DESCRIPTION,
  },
  appleWebApp: { title: TITLE, statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#08141a" },
    { media: "(prefers-color-scheme: light)", color: "#e6eeee" },
  ],
};

// Theme before first paint: dark by default, light if the user chose it.
const themeScript = `try{var t=localStorage.getItem("e360.theme");if(t)document.documentElement.dataset.theme=t}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="az" data-theme="dark" className={`${spartan.variable} antialiased`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="min-h-screen">
        <AppProvider>
          <TopBar />
          <main className="mx-auto w-full max-w-[1312px] px-6 pb-28 pt-12 md:px-16">
            <PageFade>{children}</PageFade>
          </main>
        </AppProvider>
      </body>
    </html>
  );
}
