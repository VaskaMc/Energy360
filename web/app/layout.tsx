import type { Metadata } from "next";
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

export const metadata: Metadata = {
  title: "Energy360",
  description: "Binanın saatlıq sayğac məlumatından görünməyən enerji itkisini tapır, izah edir, əvvəlcədən xəbər verir və qənaəti sübut edir",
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
