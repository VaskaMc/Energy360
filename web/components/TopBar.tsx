"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ROLE_HINT, ROLE_LABEL, useApp } from "@/lib/store";
import { dateTime, num } from "@/lib/format";
import { Button, cx } from "./ui";
import { UploadDialog } from "./UploadDialog";

const NAV = [
  { href: "/", label: "Tapıntılar" },
  { href: "/forecast/", label: "Proqnoz" },
  { href: "/savings/", label: "Qənaət" },
  { href: "/models/", label: "Modellər" },
  { href: "/assistant/", label: "Köməkçi" },
];

function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2.5" aria-label="Energy360">
      <svg width="28" height="28" viewBox="0 0 28 28" fill="none" aria-hidden>
        <rect width="28" height="28" rx="8" fill="#3056D3" />
        <path d="M6 15.5h3.2l2.3-6 4 11 2.4-6.5H22" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="text-[16px] font-semibold tracking-[-0.01em] text-ink">Energy360</span>
    </Link>
  );
}

export function TopBar() {
  const path = usePathname();
  const { buildings, buildingId, setBuilding, setUploadOpen, uploadOpen, me } = useApp();
  const canUpload = me && (me.role === "engineer" || me.role === "analyst");

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-surface/95 backdrop-blur">
      <div className="mx-auto flex h-[60px] max-w-[1280px] items-center gap-6 px-6">
        <Logo />
        <nav className="flex h-full items-stretch gap-1" aria-label="Bölmələr">
          {NAV.map((n) => {
            const active = n.href === "/" ? path === "/" : path.startsWith(n.href.slice(0, -1));
            return (
              <Link
                key={n.href}
                href={n.href}
                className={cx(
                  "relative flex items-center px-3 text-[14px] font-medium transition-colors",
                  active ? "text-ink" : "text-ink-3 hover:text-ink",
                )}
              >
                {n.label}
                {active && <span className="absolute inset-x-3 bottom-0 h-[2px] rounded-full bg-accent" />}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          {buildings.length > 0 && (
            <select
              className="select max-w-[200px]"
              aria-label="Bina"
              value={buildingId ?? ""}
              onChange={(e) => setBuilding(e.target.value)}
            >
              {buildings.map((b) => (
                <option key={b.building_id} value={b.building_id}>
                  {b.name}
                </option>
              ))}
            </select>
          )}
          {canUpload && (
            <Button variant="primary" onClick={() => setUploadOpen(true)}>
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                <path d="M8 11V2.5M4.5 6L8 2.5 11.5 6M2.5 11.5v1A1.5 1.5 0 004 14h8a1.5 1.5 0 001.5-1.5v-1" />
              </svg>
              Fayl yüklə
            </Button>
          )}
          <AccountMenu />
        </div>
      </div>
      <UploadDialog open={uploadOpen} onClose={() => setUploadOpen(false)} />
    </header>
  );
}

function AccountMenu() {
  const { me, setUser, summary, analyses, analysisId, setAnalysis } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, []);
  if (!me) return null;
  const initials = ROLE_LABEL[me.role]?.split(" ").map((w) => w[0]).join("").slice(0, 2) ?? "?";
  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex h-[38px] items-center gap-2 rounded-[var(--radius-control)] px-2 text-[14px] text-ink-2 hover:bg-sunken"
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-full bg-accent-weak text-[12px] font-semibold text-accent-strong">
          {initials}
        </span>
        <span className="hidden lg:inline">{ROLE_LABEL[me.role]}</span>
      </button>
      {open && (
        <div className="absolute right-0 top-[46px] w-[340px] rounded-[var(--radius-card)] border border-line bg-surface p-2 shadow-[var(--shadow-pop)]" role="menu">
          <p className="px-3 pb-1 pt-2 text-[12px] font-medium text-ink-3">Rol (nümayiş üçün)</p>
          {me.demo_profiles.map((p) => (
            <button
              key={p.user_id}
              onClick={() => {
                setUser(p.user_id);
                setOpen(false);
              }}
              className={cx(
                "flex w-full items-start gap-3 rounded-lg px-3 py-2 text-left hover:bg-sunken",
                p.user_id === me.user_id && "bg-sunken",
              )}
              role="menuitemradio"
              aria-checked={p.user_id === me.user_id}
            >
              <span className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", p.user_id === me.user_id ? "bg-accent" : "bg-line-strong")} />
              <span>
                <span className="block text-[14px] font-medium text-ink">{ROLE_LABEL[p.role]}</span>
                <span className="block text-[12.5px] text-ink-3">{ROLE_HINT[p.role]}</span>
              </span>
            </button>
          ))}
          {analyses.length > 1 && (
            <>
              <div className="my-2 border-t border-line" />
              <p className="px-3 pb-1 text-[12px] font-medium text-ink-3">Təhlil</p>
              <div className="px-3 pb-2">
                <select className="select w-full" value={analysisId ?? ""} onChange={(e) => setAnalysis(e.target.value)}>
                  {analyses.map((a) => (
                    <option key={a.analysis_id} value={a.analysis_id}>
                      {dateTime(a.created_at)} · {a.episode_count} tapıntı
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}
          {summary && (
            <>
              <div className="my-2 border-t border-line" />
              <div className="space-y-1 px-3 pb-2 text-[12.5px] text-ink-3">
                <p>
                  Model: <span className="text-ink-2">{summary.model_version}</span>
                </p>
                <p>
                  Fayl: <span className="font-mono text-ink-2">{summary.sha256.slice(0, 12)}</span> · {num(summary.series.length)} saat
                </p>
                <p>
                  <a href="/classic/" className="text-accent hover:underline">
                    Köhnə interfeys
                  </a>
                </p>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
