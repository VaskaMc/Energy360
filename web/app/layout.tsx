import type { Metadata, Viewport } from "next";
import { Lexend } from "next/font/google";
import "./globals.css";
import { AppProvider } from "@/lib/store";
import { TopBar } from "@/components/TopBar";
import { PageFade } from "@/components/Motion";
import { ServiceWorker } from "@/components/ServiceWorker";

// Lexend: drawn for easy reading, sturdier than League Spartan (feedback: "too thin"), with every Azerbaijani letter
// (ə Ə ğ ş ı İ), checked glyph by glyph; Jost, Rubik, Figtree, Manrope and many others lack ə.
// next/font downloads it at build time and serves it from our own files, so the app still works offline.
const lexend = Lexend({
  variable: "--font-lexend",
  subsets: ["latin", "latin-ext"],
  weight: ["300", "400", "500", "600"],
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
  // Installed to the home screen: full screen, the page runs under the status bar (safe-area padding in TopBar).
  // Next emits mobile-web-app-capable; older iOS only reads the apple- prefixed name.
  appleWebApp: { title: TITLE, statusBarStyle: "black-translucent" },
  other: { "apple-mobile-web-app-capable": "yes" },
};

// The app's theme is its own (dark unless the user picked light), not the OS's, so there is one theme-color tag;
// the script below and the theme toggle keep it in step with data-theme.
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  interactiveWidget: "resizes-content",
  themeColor: "#08141a",
};

// Theme before first paint: dark by default, light if the user chose it.
const themeScript = `try{var t=localStorage.getItem("e360.theme");if(t){document.documentElement.dataset.theme=t;if(t==="light")document.querySelectorAll('meta[name="theme-color"]').forEach(function(m){m.content="#e6eeee"})}}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="az" data-theme="dark" className={`${lexend.variable} antialiased`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="min-h-screen">
        <AppProvider>
          <TopBar />
          <div className="xl:pl-[var(--sidebar-w)]">
          <main id="main" className="px-page mx-auto w-full max-w-[1280px] pb-[calc(7rem+env(safe-area-inset-bottom))] pt-10 md:pt-12 xl:pt-16">
            <PageFade>{children}</PageFade>
            <p className="mt-24 border-t border-line pt-6 text-[14px] text-ink-3">
              <a href="/models/" className="hit underline decoration-line-strong underline-offset-4 hover:text-ink">
                Necə işləyir: modellər və dəqiqlik
              </a>
            </p>
          </main>
          </div>
        </AppProvider>
        <ServiceWorker />
      </body>
    </html>
  );
}
