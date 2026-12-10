"use client";

import { useEffect, useState } from "react";
import { API_BASE, get } from "@/lib/api";
import { buttonClass } from "@/components/ui";

type Id = "windows" | "macos" | "android";
type Item = { id: Id; file: string; size: number };
type List = { version: string | null; files: Item[] };

const INFO: Record<Id, { name: string; needs: string; kind: string; how: string }> = {
  windows: {
    name: "Windows",
    needs: "Windows 10 və 11, 64-bit",
    kind: "ZIP",
    how: "ZIP-i tam çıxarın və Energy360.exe-ni açın. Windows xəbərdarlıq etsə: More info → Run anyway.",
  },
  macos: {
    name: "macOS",
    needs: "macOS 14+, Apple silicon (M1 və sonrakı)",
    kind: "DMG",
    how: "Energy360-ı Applications qovluğuna sürüşdürün. macOS açmasa: System Settings → Privacy & Security → Open Anyway.",
  },
  android: {
    name: "Android",
    needs: "Android 8.0+",
    kind: "APK",
    how: "Faylı telefonda açın və bu mənbədən quraşdırmaya icazə verin. Tətbiq bu saytı açır, internet lazımdır.",
  },
};

/** The visitor's system: one of the apps, "ios", or null. iPadOS reports itself as a Mac with a touch screen. */
function system(): Id | "ios" | null {
  const ua = navigator.userAgent;
  if (/Android/i.test(ua)) return "android";
  if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return "ios";
  if (/Macintosh|Mac OS X/.test(ua)) return "macos";
  if (/Windows/.test(ua)) return "windows";
  return null;
}

const mb = (b: number) => {
  const v = b / 1e6;
  return `${v < 10 ? v.toFixed(1).replace(".", ",") : Math.round(v)} MB`;
};

/** The apps, served by this server (GET /api/downloads; the GitHub repo is private). Renders nothing when the server
 *  has none (the desktop app, a local checkout) and inside the Android app itself. */
export function Downloads() {
  const [state, setState] = useState<{ list: List; os: ReturnType<typeof system> } | null>(null);

  useEffect(() => {
    if ((window as { Capacitor?: unknown }).Capacitor) return;
    let alive = true;
    get<List>("/api/downloads")
      .then((list) => alive && setState({ list, os: system() }))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  if (!state?.list.files.length) return null;
  const { list, os } = state;

  return (
    <section className="mt-20" aria-labelledby="apps-title">
      <h2 id="apps-title" className="text-[28px] font-light sm:text-[30px]">
        Proqramı endirin
      </h2>
      <p className="mt-2 max-w-[820px] text-[14.5px] leading-relaxed text-ink-3">
        Kompüter proqramı internetsiz işləyir: fayllar və analizlər yalnız sizin kompüterdə qalır.
        {list.version && <> Versiya {list.version}.</>}
      </p>
      <ul className="mt-6 grid gap-5 lg:grid-cols-3">
        {[...list.files].sort((a, b) => Number(b.id === os) - Number(a.id === os)).map((f) => {
          const i = INFO[f.id];
          return (
            <li key={f.id} className="flex flex-col border border-line bg-surface p-6">
              <p className="flex items-baseline justify-between gap-4">
                <span className="text-[19px] text-ink">{i.name}</span>
                {os === f.id && <span className="text-[13px] text-ink-3">Sizin sistem</span>}
              </p>
              <p className="mt-1.5 text-[14px] text-ink-3">{i.needs}</p>
              <p className="mt-4 text-[14.5px] leading-relaxed text-ink-2">{i.how}</p>
              <div className="mt-auto flex items-center gap-4 pt-6">
                <a href={`${API_BASE}/downloads/${f.file}`} download className={buttonClass("secondary", "sm")}>
                  Endir
                </a>
                <span className="num text-[13px] text-ink-3">
                  {i.kind} · {mb(f.size)}
                </span>
              </div>
            </li>
          );
        })}
      </ul>
      <p className={`mt-5 text-[14px] ${os === "ios" ? "text-ink-2" : "text-ink-3"}`}>iPhone və iPad: bu saytı Safari-də açın, Paylaş → Ana ekrana əlavə et.</p>
    </section>
  );
}
