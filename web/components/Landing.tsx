"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { approx, num, period } from "@/lib/format";
import { causeTitle } from "@/lib/causes";
import { useApp } from "@/lib/store";
import { Logo } from "@/components/Logo";
import { buttonClass } from "@/components/ui";
import { buildScene } from "@/components/building/data";

/** The front page at energy360.dev: the loaded building's real year (one bar a day, the found excess in mercan, swept in
 *  from January to December), its totals and its three costliest findings. It opens with the wordmark and a dive into
 *  the buta. "Panelə keç" lifts it away into the dashboard at /panel/. The Android shell skips it. */

const I = 1500; // the opening: the logo, then a dive into the buta

function useCount(target: number, start: boolean, ms = 1400) {
  const [v, setV] = useState(0);
  useEffect(() => {
    if (!start) return;
    let raf = 0;
    const t0 = performance.now();
    const tick = (now: number) => {
      const k = Math.min(1, (now - t0) / ms);
      setV(target * (1 - (1 - k) ** 3));
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, start, ms]);
  return v;
}

export function Landing() {
  const router = useRouter();
  const { summary, episodes, openUpload } = useApp();
  const [leaving, setLeaving] = useState(false);
  const [counting, setCounting] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const t = setTimeout(() => setCounting(true), I + 900);
    return () => {
      document.body.style.overflow = prev;
      clearTimeout(t);
    };
  }, []);

  const year = useMemo(() => {
    if (!summary?.series?.length) return null;
    const scene = buildScene(summary, episodes);
    const days: { a: number; x: number }[] = [];
    let total = 0;
    for (let i = 0; i < scene.series.length; i += 24) {
      let a = 0;
      let x = 0;
      for (let k = i; k < Math.min(scene.series.length, i + 24); k++) {
        a += scene.series[k].actual;
        x += scene.excess[k];
      }
      total += a;
      days.push({ a, x });
    }
    const max = Math.max(...days.map((d) => d.a), 1);
    // the dashboard's own totals, so the two pages never disagree
    return { days, max, total: summary.total_kwh || total, excess: summary.excess_kwh, label: summary.series[0].timestamp.slice(0, 4) };
  }, [summary, episodes]);

  const kwh = useCount(year?.excess ?? 0, counting);
  const azn = useCount((year?.excess ?? 0) * (summary?.building?.tariff ?? 0), counting);
  const n = useCount(episodes.length, counting, 900);

  // the Android shell opens straight into the panel
  useEffect(() => {
    if ((window as { Capacitor?: unknown }).Capacitor) router.replace("/panel/");
  }, [router]);

  const go = (after?: () => void) => {
    setLeaving(true);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setTimeout(
      () => {
        router.push("/panel/");
        after?.();
      },
      reduce ? 0 : 600,
    );
  };

  const D = year?.days.length ?? 365;
  return (
    <div
      ref={root}
      className={`l360 fixed inset-0 z-[200] flex flex-col overflow-y-auto bg-bg text-ink ${leaving ? "l360-out" : ""}`}
      role="dialog"
      aria-modal="true"
      aria-label="Energy360"
    >
      <style>{CSS}</style>
      {/* the opening: the wordmark, then the camera dives into the buta and the page opens out of it */}
      <div className="l360-intro pointer-events-none fixed inset-0 z-10 flex items-center justify-center bg-bg" aria-hidden>
        <div className="l360-dive">
          <Logo height={56} />
        </div>
      </div>
      <header className="px-page flex h-[72px] shrink-0 items-center justify-between pt-[env(safe-area-inset-top)] sm:h-[88px]">
        <span className="l360-in" style={{ animationDelay: `${I + 0}ms` }}>
          <Logo height={22} />
        </span>
        <button type="button" onClick={() => go()} className={buttonClass("secondary", "sm", "l360-in")} style={{ animationDelay: `${I + 120}ms` }}>
          Panelə keç
        </button>
      </header>

      <main className="px-page mx-auto flex w-full max-w-[1280px] flex-1 flex-col justify-center pb-10">
        <h1 className="l360-in display max-w-[920px] text-[38px] leading-[1.08] text-ink sm:text-[56px] lg:text-[68px]" style={{ animationDelay: `${I + 180}ms` }}>
          Sayğac hər saatı yazır. <span className="text-ink-3">Energy360 itkini tapır.</span>
        </h1>
        <p className="l360-in mt-6 max-w-[640px] text-[16px] leading-relaxed text-ink-2 sm:text-[18px]" style={{ animationDelay: `${I + 320}ms` }}>
          Binanın saatlıq sayğac faylını yükləyin: artıq sərfin nə vaxt və günün hansı hissəsində olduğunu, neçə kVt·saat və manat itdiyini, səbəbini və
          nə etmək lazım olduğunu sadə dildə görəcəksiniz.
        </p>
        <div className="l360-in mt-8 flex flex-wrap gap-3" style={{ animationDelay: `${I + 440}ms` }}>
          <button type="button" onClick={() => go()} className={buttonClass("primary")}>
            Panelə keç
          </button>
          <button type="button" onClick={() => go(() => openUpload("file"))} className={buttonClass("secondary")}>
            Öz faylınızı yükləyin
          </button>
        </div>

        {year && (
          <figure className="mt-12 sm:mt-16">
            <div className="relative h-[120px] sm:h-[170px]" aria-hidden>
              <svg className="absolute inset-0 h-full w-full" viewBox={`0 0 ${D} 100`} preserveAspectRatio="none">
                {year.days.map((d, i) => {
                  const h = (d.a / year.max) * 98;
                  return <rect key={i} className="l360-bar" x={i} y={100 - h} width={0.7} height={h} fill="var(--ink-4)" opacity={0.55} style={{ animationDelay: `${I + 500 + i * 3}ms` }} />;
                })}
              </svg>
              {/* the excess, revealed by a sweep from January to December */}
              <div className="l360-sweep absolute inset-0">
                <svg className="absolute inset-0 h-full w-full" viewBox={`0 0 ${D} 100`} preserveAspectRatio="none">
                  {year.days.map((d, i) => {
                    if (d.x <= 0) return null;
                    const h = (d.a / year.max) * 98;
                    const hx = Math.min(h, (d.x / year.max) * 98 * 4);
                    return <rect key={i} x={i} y={100 - h} width={0.7} height={hx} fill="var(--mercan)" />;
                  })}
                </svg>
              </div>
              <div className="l360-scan absolute -bottom-2 -top-2 w-px bg-ink" />
            </div>
            <figcaption className="l360-in mt-3 text-[13px] text-ink-4" style={{ animationDelay: `${I + 900}ms` }}>
              {summary?.building?.name ?? "Bina"}, {year.label}: hər sütun bir gündür, mərcan hissə tapılan artıq sərfdir (gündəlik artıq 4 dəfə böyüdülüb).
            </figcaption>
          </figure>
        )}

        {year && (
          <dl className="l360-in mt-10 grid grid-cols-2 gap-x-8 gap-y-6 border-t border-line pt-6 sm:grid-cols-4" style={{ animationDelay: `${I + 1000}ms` }}>
            <div>
              <dt className="text-[13px] text-ink-3">Tapıntı</dt>
              <dd className="num mt-1 text-[28px] text-ink sm:text-[34px]">{num(Math.round(n))}</dd>
            </div>
            <div>
              <dt className="text-[13px] text-ink-3">Artıq sərf</dt>
              <dd className="num mt-1 text-[28px] text-ink sm:text-[34px]">
                {num(Math.round(kwh))} <span className="text-[15px] text-ink-3">kVt·saat</span>
              </dd>
            </div>
            <div>
              <dt className="text-[13px] text-ink-3">Pulla</dt>
              <dd className="num mt-1 text-[28px] text-ink sm:text-[34px]">
                ≈ {approx(azn)} <span className="text-[15px] text-ink-3">AZN</span>
              </dd>
            </div>
            <div>
              <dt className="text-[13px] text-ink-3">İllik sərfdən</dt>
              <dd className="num mt-1 text-[28px] text-ink sm:text-[34px]">
                {num((kwh / Math.max(year.total, 1)) * 100, 1)} <span className="text-[15px] text-ink-3">%</span>
              </dd>
            </div>
          </dl>
        )}

        {episodes.length > 0 && (
          <ol className="l360-in mt-10 grid gap-px border border-line bg-line sm:grid-cols-3" style={{ animationDelay: `${I + 1150}ms` }}>
            {[...episodes]
              .sort((a, b) => b.excess_kwh - a.excess_kwh)
              .slice(0, 3)
              .map((e, k) => (
                <li key={e.ep_id} className="bg-bg p-5">
                  <p className="num text-[13px] text-mercan">{k + 1}</p>
                  <p className="mt-2 text-[16px] leading-snug text-ink">{causeTitle(e.cause_class)}</p>
                  <p className="mt-2 text-[13px] text-ink-3">
                    {period(e.start_date, e.end_date)} · {e.part_of_day}
                  </p>
                  <p className="num mt-4 text-[22px] text-ink">
                    ≈ {approx(e.excess_kwh * (summary?.building?.tariff ?? 0))} <span className="text-[13px] text-ink-3">AZN</span>
                  </p>
                </li>
              ))}
          </ol>
        )}
      </main>

      <footer className="l360-in px-page flex shrink-0 flex-wrap justify-between gap-2 pb-[calc(1.25rem+env(safe-area-inset-bottom))] text-[12.5px] text-ink-4" style={{ animationDelay: `${I + 1100}ms` }}>
        <span>SOCAR Energy AI Hackathon, 2026 · Energy360 komandası</span>
        <span>Məlumat binadan çıxmır: hesablamalar serverdə və ya öz kompüterinizdə aparılır.</span>
      </footer>
    </div>
  );
}

const CSS = `
.l360-intro { animation: l360-intro-out 0.5s ease 1.25s forwards; }
@keyframes l360-intro-out { to { opacity: 0; visibility: hidden; } }
.l360-dive { transform-origin: 51.8% 52%; opacity: 0; animation: l360-logo 0.45s ease 0.05s forwards, l360-zoom 1.1s cubic-bezier(0.7, 0, 0.84, 0) 0.55s forwards; }
@keyframes l360-logo { to { opacity: 1; } }
@keyframes l360-zoom { to { transform: scale(90); } }
.l360 { transition: transform 0.8s cubic-bezier(0.7, 0, 0.2, 1), opacity 0.8s ease; }
.l360-out { transform: translateY(-100%); opacity: 0.6; }
.l360-in { opacity: 0; transform: translateY(14px); animation: l360-rise 0.7s cubic-bezier(0.2, 0.7, 0.2, 1) forwards; }
@keyframes l360-rise { to { opacity: 1; transform: none; } }
.l360-bar { transform-box: fill-box; transform-origin: bottom; transform: scaleY(0); animation: l360-grow 0.5s cubic-bezier(0.2, 0.7, 0.2, 1) forwards; }
@keyframes l360-grow { to { transform: scaleY(1); } }
.l360-sweep { clip-path: inset(0 100% 0 0); animation: l360-wipe 3.2s cubic-bezier(0.45, 0, 0.3, 1) 3.1s forwards; }
@keyframes l360-wipe { to { clip-path: inset(0 0 0 0); } }
.l360-scan { left: 0; opacity: 0; animation: l360-move 3.2s cubic-bezier(0.45, 0, 0.3, 1) 3.1s forwards; }
@keyframes l360-move { 0% { left: 0; opacity: 0.9; } 92% { opacity: 0.9; } 100% { left: 100%; opacity: 0; } }
@media (prefers-reduced-motion: reduce) {
  .l360, .l360-in, .l360-bar, .l360-sweep, .l360-scan, .l360-dive { animation: none !important; transition: none !important; }
  .l360-intro { display: none; }
  .l360-in { opacity: 1; transform: none; }
  .l360-bar { transform: none; }
  .l360-sweep { clip-path: none; }
  .l360-scan { display: none; }
}
`;
