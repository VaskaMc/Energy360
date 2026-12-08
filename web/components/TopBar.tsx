"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ROLE_HINT, ROLE_LABEL, useApp } from "@/lib/store";
import { dateTime, num } from "@/lib/format";
import { cx } from "./ui";
import { UploadDialog } from "./UploadDialog";
import { Logo } from "./Logo";

const NAV = [
  { href: "/", label: "Tapıntılar" },
  { href: "/portfolio/", label: "Portfel" },
  { href: "/forecast/", label: "Proqnoz" },
  { href: "/savings/", label: "Qənaət" },
  { href: "/models/", label: "Modellər" },
  { href: "/assistant/", label: "Köməkçi" },
];

function useTheme() {
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  useEffect(() => {
    setTheme((document.documentElement.dataset.theme as "dark" | "light") ?? "dark");
  }, []);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("e360.theme", next);
    } catch {}
    setTheme(next);
  };
  return { theme, toggle };
}

export function TopBar() {
  const path = usePathname();
  const { buildings, buildingId, setBuilding, setUploadOpen, uploadOpen, me } = useApp();
  const canUpload = me && (me.role === "engineer" || me.role === "analyst");
  const { theme, toggle } = useTheme();

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-bg/90 backdrop-blur">
      <div className="mx-auto flex h-[72px] max-w-[1440px] items-center gap-10 px-6 md:px-16">
        <Link href="/" className="shrink-0 text-ink" aria-label="Energy360 · ana səhifə">
          <Logo height={22} className="block" />
        </Link>
        <nav className="mx-auto hidden items-center gap-8 lg:flex" aria-label="Bölmələr">
          {NAV.map((n) => {
            const active = n.href === "/" ? path === "/" : path.startsWith(n.href.slice(0, -1));
            return (
              <Link key={n.href} href={n.href} className={cx("eyebrow transition-colors", active ? "text-ink" : "text-ink-3 hover:text-ink")} aria-current={active ? "page" : undefined}>
                {n.label}
                <span key={active ? path : "off"} className={cx("mx-auto mt-1 block h-px", active ? "motion-draw-x w-full bg-mercan" : "w-0")} aria-hidden />
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex items-center gap-3 lg:ml-0">
          {buildings.length > 1 && (
            <select className="select max-w-[180px]" aria-label="Bina" value={buildingId ?? ""} onChange={(e) => setBuilding(e.target.value)}>
              {buildings.map((b) => (
                <option key={b.building_id} value={b.building_id}>
                  {b.name}
                </option>
              ))}
            </select>
          )}
          {canUpload && (
            <button
              onClick={() => setUploadOpen(true)}
              className="eyebrow inline-flex h-10 items-center gap-2.5 border border-line-strong px-4 text-ink transition-colors hover:border-fill hover:bg-fill hover:text-fill-text"
            >
              <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                <path d="M8 11V2.5M4.5 6L8 2.5 11.5 6M2.5 13.5h11" />
              </svg>
              Fayl yüklə
            </button>
          )}
          <button onClick={toggle} className="flex h-10 w-10 items-center justify-center text-ink-3 hover:text-ink" aria-label={theme === "dark" ? "İşıqlı mövzu" : "Qaranlıq mövzu"}>
            {theme === "dark" ? (
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" aria-hidden>
                <circle cx="9" cy="9" r="3.2" />
                <path d="M9 1.5v2M9 14.5v2M1.5 9h2M14.5 9h2M3.7 3.7l1.4 1.4M12.9 12.9l1.4 1.4M3.7 14.3l1.4-1.4M12.9 5.1l1.4-1.4" />
              </svg>
            ) : (
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" aria-hidden>
                <path d="M14.8 11.2A6.2 6.2 0 016.8 3.2a6.2 6.2 0 108 8z" />
              </svg>
            )}
          </button>
          <AccountMenu />
        </div>
      </div>
      <nav className="flex gap-6 overflow-x-auto border-t border-line px-6 py-3 lg:hidden" aria-label="Bölmələr">
        {NAV.map((n) => (
          <Link key={n.href} href={n.href} className="eyebrow whitespace-nowrap text-ink-3 hover:text-ink">
            {n.label}
          </Link>
        ))}
      </nav>
      <UploadDialog open={uploadOpen} onClose={() => setUploadOpen(false)} />
    </header>
  );
}

function AccountMenu() {
  const { me, setUser, summary, analyses, analysisId, setAnalysis } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, []);
  if (!me) return null;
  const initials = (ROLE_LABEL[me.role] ?? "?")
    .split(" ")
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex h-10 w-10 items-center justify-center rounded-full border border-line-strong text-[12px] tracking-[0.1em] text-ink hover:border-ink"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Rol: ${ROLE_LABEL[me.role]}`}
      >
        {initials}
      </button>
      {open && (
        <div className="absolute right-0 top-[52px] w-[360px] border border-line-strong bg-panel shadow-[var(--shadow-pop)]" role="menu">
          <p className="eyebrow px-5 pb-2 pt-5 text-ink-4">Rol · nümayiş üçün</p>
          {me.demo_profiles.map((p) => (
            <button
              key={p.user_id}
              onClick={() => {
                setUser(p.user_id);
                setOpen(false);
              }}
              className="flex w-full items-center justify-between gap-4 border-t border-line px-5 py-3.5 text-left hover:bg-sunken"
              role="menuitemradio"
              aria-checked={p.user_id === me.user_id}
            >
              <span>
                <span className="block text-[16px] font-light text-ink">{ROLE_LABEL[p.role]}</span>
                <span className="block text-[13px] text-ink-4">{ROLE_HINT[p.role]}</span>
              </span>
              {p.user_id === me.user_id ? <span className="h-[7px] w-[7px] rounded-full bg-mercan" aria-hidden /> : <span className="text-ink-4">→</span>}
            </button>
          ))}
          {analyses.length > 1 && (
            <div className="border-t border-line px-5 py-4">
              <p className="eyebrow mb-2 text-ink-4">Təhlil</p>
              <select className="select w-full" value={analysisId ?? ""} onChange={(e) => setAnalysis(e.target.value)}>
                {analyses.map((a) => (
                  <option key={a.analysis_id} value={a.analysis_id}>
                    {dateTime(a.created_at)} · {a.episode_count} tapıntı
                  </option>
                ))}
              </select>
            </div>
          )}
          {summary && (
            <div className="space-y-1 border-t border-line px-5 py-4 text-[13px] text-ink-4">
              <p>
                Model <span className="text-ink-3">{summary.model_version}</span>
              </p>
              <p>
                Fayl <span className="font-mono text-ink-3">{summary.sha256.slice(0, 12)}</span> · {num(summary.series.length)} saat
              </p>
              <p className="pt-1">
                <a href="/classic/" className="eyebrow text-ink-3 underline decoration-line-strong underline-offset-4 hover:text-ink">
                  Köhnə interfeys
                </a>
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
