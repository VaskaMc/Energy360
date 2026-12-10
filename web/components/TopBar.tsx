"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { NETWORK_ERROR } from "@/lib/api";
import { ROLE_HINT, ROLE_LABEL, useApp } from "@/lib/store";
import { dateTime, num } from "@/lib/format";
import { cx } from "./ui";
import { UploadDialog } from "./UploadDialog";
import { Logo } from "./Logo";
import { useApps } from "./Downloads";

const NAV = [
  { href: "/panel/", label: "Tapıntılar" },
  { href: "/review/", label: "Yoxlama" },
  { href: "/live/", label: "Canlı" },
  { href: "/building/", label: "Bina" },
  { href: "/portfolio/", label: "Portfel" },
  { href: "/forecast/", label: "Proqnoz" },
  { href: "/models/", label: "Modellər" },
  { href: "/savings/", label: "Qənaət" },
  { href: "/assistant/", label: "Köməkçi" },
];

const isActive = (href: string, path: string) => (href === "/" ? path === "/" : path.startsWith(href.slice(0, -1)));

// Browser chrome (Android status bar, installed app) follows the app's theme, not the OS's.
const THEME_COLOR = { dark: "#08141a", light: "#e6eeee" } as const;
type Theme = keyof typeof THEME_COLOR;

function subscribeTheme(cb: () => void) {
  const mo = new MutationObserver(cb);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => mo.disconnect();
}
const readTheme = (): Theme => (document.documentElement.dataset.theme === "light" ? "light" : "dark");

function useTheme() {
  const theme = useSyncExternalStore(subscribeTheme, readTheme, () => "dark" as Theme);
  const set = (next: Theme) => {
    document.documentElement.dataset.theme = next;
    document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((m) => (m.content = THEME_COLOR[next]));
    try {
      localStorage.setItem("e360.theme", next);
    } catch {}
  };
  return { theme, set, toggle: () => set(theme === "dark" ? "light" : "dark") };
}

function subscribeOnline(cb: () => void) {
  window.addEventListener("online", cb);
  window.addEventListener("offline", cb);
  return () => {
    window.removeEventListener("online", cb);
    window.removeEventListener("offline", cb);
  };
}

const FOCUSABLE = 'a[href], button:not([disabled]), select:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])';

function SunMoon({ theme }: { theme: Theme }) {
  return theme === "dark" ? (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" aria-hidden>
      <circle cx="9" cy="9" r="3.2" />
      <path d="M9 1.5v2M9 14.5v2M1.5 9h2M14.5 9h2M3.7 3.7l1.4 1.4M12.9 12.9l1.4 1.4M3.7 14.3l1.4-1.4M12.9 5.1l1.4-1.4" />
    </svg>
  ) : (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" aria-hidden>
      <path d="M14.8 11.2A6.2 6.2 0 016.8 3.2a6.2 6.2 0 108 8z" />
    </svg>
  );
}

function UploadIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M8 11V2.5M4.5 6L8 2.5 11.5 6M2.5 13.5h11" />
    </svg>
  );
}

export function TopBar() {
  // "Yüklə" (the apps) only when this server offers them: not in the desktop app, not inside the Android app
  const apps = useApps();
  const nav = apps ? [...NAV, { href: "/download/", label: "Yüklə" }] : NAV;
  const path = usePathname();
  const { buildings, buildingId, setBuilding, setUploadOpen, uploadOpen, openUpload, me, episodes } = useApp();
  const canUpload = me && (me.role === "engineer" || me.role === "analyst");
  const { theme, set: setTheme, toggle } = useTheme();
  const [menu, setMenu] = useState(false);
  const [menuPath, setMenuPath] = useState(path);
  const headerRef = useRef<HTMLElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const menuBtn = useRef<HTMLButtonElement>(null);

  // Any navigation (a link, back, forward) closes the menu.
  if (menuPath !== path) {
    setMenuPath(path);
    setMenu(false);
  }

  // The header's height (safe area + bar + offline line) places the menu sheet right under it.
  useEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => document.documentElement.style.setProperty("--header-h", `${el.offsetHeight}px`));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Open menu: the page behind is locked and inert, focus moves in and stays in, Escape closes it.
  useEffect(() => {
    if (!menu) return;
    const html = document.documentElement;
    const main = document.getElementById("main");
    html.classList.add("scroll-lock");
    main?.setAttribute("inert", "");
    (panelRef.current?.querySelector<HTMLElement>("a[aria-current]") ?? panelRef.current?.querySelector<HTMLElement>("a"))?.focus();
    const wide = window.matchMedia("(min-width: 1280px)"); // from xl the sidebar shows every section
    const onWide = () => wide.matches && setMenu(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenu(false);
        menuBtn.current?.focus();
        return;
      }
      if (e.key !== "Tab" || !panelRef.current || !menuBtn.current) return;
      const items = [menuBtn.current, ...panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
      const i = items.indexOf(document.activeElement as HTMLElement);
      const next = e.shiftKey ? (i <= 0 ? items.length - 1 : i - 1) : i === -1 || i === items.length - 1 ? 0 : i + 1;
      e.preventDefault();
      items[next]?.focus();
    };
    wide.addEventListener("change", onWide);
    document.addEventListener("keydown", onKey);
    return () => {
      html.classList.remove("scroll-lock");
      main?.removeAttribute("inert");
      wide.removeEventListener("change", onWide);
      document.removeEventListener("keydown", onKey);
    };
  }, [menu]);

  const buildingSelect = (className: string) =>
    buildings.length > 1 && (
      <select className={cx("select", className)} aria-label="Bina" value={buildingId ?? ""} onChange={(e) => setBuilding(e.target.value)}>
        {buildings.map((b) => (
          <option key={b.building_id} value={b.building_id}>
            {b.name}
          </option>
        ))}
      </select>
    );

  return (
    <>
      <header ref={headerRef} className={cx("sticky top-0 z-30 border-b border-line backdrop-blur xl:hidden", menu ? "bg-bg" : "bg-bg/90")}>
        <div className="status-strip h-[env(safe-area-inset-top)]" aria-hidden />
        <div className="px-page mx-auto flex h-16 max-w-[1440px] items-center gap-6 lg:h-[72px] xl:gap-10">
          <Link href="/panel/" className="flex h-11 shrink-0 items-center text-ink" aria-label="Energy360 · ana səhifə">
            <Logo height={22} className="block" />
          </Link>
          <div className="ml-auto flex items-center gap-2 md:gap-3">
            {buildingSelect("hidden max-w-[180px] md:block")}
            {canUpload && (
              <button
                onClick={() => openUpload("sample")}
                className="eyebrow hidden h-11 items-center whitespace-nowrap px-3 text-ink-3 transition-colors hover:text-ink md:inline-flex lg:h-10"
              >
                Demo məlumatı
              </button>
            )}
            {canUpload && (
              <button
                onClick={() => setUploadOpen(true)}
                className="eyebrow hidden h-11 items-center gap-2.5 whitespace-nowrap border border-line-strong px-4 text-ink transition-colors hover:border-fill hover:bg-fill hover:text-fill-text md:inline-flex lg:h-10"
              >
                <UploadIcon />
                Fayl yüklə
              </button>
            )}
            <button
              onClick={toggle}
              className="hidden h-11 w-11 items-center justify-center text-ink-3 hover:text-ink md:flex lg:h-10 lg:w-10"
              aria-label={theme === "dark" ? "İşıqlı mövzu" : "Qaranlıq mövzu"}
            >
              <SunMoon theme={theme} />
            </button>
            <AccountMenu />
            <button
              ref={menuBtn}
              onClick={() => setMenu((v) => !v)}
              className="-mr-2.5 flex h-11 w-11 items-center justify-center text-ink xl:hidden"
              aria-expanded={menu}
              aria-controls="mobile-nav"
              aria-label={menu ? "Menyunu bağla" : "Menyu"}
            >
              <svg width="22" height="22" viewBox="0 0 22 22" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" aria-hidden>
                {menu ? <path d="M5.5 5.5l11 11M16.5 5.5l-11 11" /> : <path d="M3 8h16M3 14h16" />}
              </svg>
            </button>
          </div>
        </div>
        <ConnectionNotice />
      </header>
      {/* outside the header: the header is hidden from 1280 px, and a dialog inside a hidden parent would not show */}
      <UploadDialog open={uploadOpen} onClose={() => setUploadOpen(false)} />

      {/* From 1280 px: the sections, the building and the tools in a fixed sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[var(--sidebar-w)] flex-col border-r border-line bg-bg xl:flex" aria-label="Energy360">
        <Link href="/panel/" className="flex h-[88px] shrink-0 items-center px-7 text-ink" aria-label="Energy360 · ana səhifə">
          <Logo height={20} className="block" />
        </Link>
        {buildings.length > 1 && (
          <div className="px-4 pb-5">
            <p className="eyebrow mb-2 px-3 text-ink-4">Bina</p>
            {buildingSelect("w-full")}
          </div>
        )}
        <nav aria-label="Bölmələr" className="px-4">
          <ul className="space-y-1">
            {nav.map((n) => {
              const active = isActive(n.href, path);
              const count = n.href === "/panel/" && episodes.length ? episodes.length : null;
              return (
                <li key={n.href}>
                  <Link
                    href={n.href}
                    aria-current={active ? "page" : undefined}
                    className={cx(
                      "flex h-11 items-center gap-3 px-3 text-[15px] transition-colors",
                      active ? "bg-surface text-ink" : "text-ink-3 hover:text-ink",
                    )}
                  >
                    <span className="flex-1">{n.label}</span>
                    {count !== null && <span className="num text-[13px] text-ink-4">{count}</span>}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="mt-auto space-y-3 px-4 pb-6">
          <SideNotice />
          {canUpload && (
            <button
              onClick={() => setUploadOpen(true)}
              className="eyebrow inline-flex h-11 w-full items-center justify-center gap-2.5 border border-line-strong text-ink transition-colors hover:border-fill hover:bg-fill hover:text-fill-text"
            >
              <UploadIcon />
              Fayl yüklə
            </button>
          )}
          {canUpload && (
            <button
              onClick={() => openUpload("sample")}
              className="eyebrow inline-flex h-11 w-full items-center justify-center text-ink-3 transition-colors hover:text-ink"
            >
              Demo məlumatı
            </button>
          )}
          <div className="flex items-center gap-2 border-t border-line pt-4">
            <AccountMenu side />
            <button
              onClick={toggle}
              className="flex h-11 w-11 shrink-0 items-center justify-center text-ink-3 hover:text-ink"
              aria-label={theme === "dark" ? "İşıqlı mövzu" : "Qaranlıq mövzu"}
            >
              <SunMoon theme={theme} />
            </button>
          </div>
        </div>
      </aside>

      {/* Phones, tablets and small laptops (below 1280 px): the sections as a sheet under the header. Tools that do not fit the bar live here too. */}
      <div
        id="mobile-nav"
        ref={panelRef}
        hidden={!menu}
        className="fixed inset-x-0 bottom-0 z-20 overflow-y-auto overscroll-contain bg-bg xl:hidden"
        style={{ top: "var(--header-h, 64px)" }}
      >
        <div className="motion-fade">
        <nav aria-label="Bölmələr" className="px-page pt-4">
          <ul>
            {nav.map((n) => {
              const active = isActive(n.href, path);
              return (
                <li key={n.href} className="border-b border-line">
                  <Link
                    href={n.href}
                    onClick={() => setMenu(false)}
                    aria-current={active ? "page" : undefined}
                    className={cx("flex min-h-[64px] items-center justify-between gap-4 text-[28px] font-light tracking-[-0.01em]", active ? "text-ink" : "text-ink-3 hover:text-ink")}
                  >
                    {n.label}
                    {active && <span className="h-[7px] w-[7px] rounded-full bg-mercan" aria-hidden />}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="px-page space-y-6 pb-[calc(2.5rem+env(safe-area-inset-bottom))] pt-10 md:hidden">
          {buildings.length > 1 && (
            <div>
              <p className="eyebrow mb-2 text-ink-4">Bina</p>
              {buildingSelect("w-full")}
            </div>
          )}
          {canUpload && (
            <button
              onClick={() => {
                setMenu(false);
                setUploadOpen(true);
              }}
              className="eyebrow inline-flex h-12 w-full items-center justify-center gap-2.5 border border-line-strong text-ink transition-colors hover:border-fill hover:bg-fill hover:text-fill-text"
            >
              <UploadIcon />
              Fayl yüklə
            </button>
          )}
          {canUpload && (
            <button
              onClick={() => {
                setMenu(false);
                openUpload("sample");
              }}
              className="eyebrow inline-flex h-12 w-full items-center justify-center border border-line text-ink-2 transition-colors hover:border-line-strong hover:text-ink"
            >
              Demo məlumatını yüklə
            </button>
          )}
          <div className="flex items-center justify-between gap-4 border-y border-line py-1">
            <span className="eyebrow text-ink-4">Mövzu</span>
            <div className="flex">
              {(["dark", "light"] as const).map((t) => (
                <button
                  key={t}
                  onClick={() => setTheme(t)}
                  aria-pressed={theme === t}
                  className={cx("eyebrow flex h-12 items-center gap-2 px-3", theme === t ? "text-ink" : "text-ink-4 hover:text-ink-2")}
                >
                  <SunMoon theme={t === "dark" ? "light" : "dark"} />
                  {t === "dark" ? "Qaranlıq" : "İşıqlı"}
                </button>
              ))}
            </div>
          </div>
        </div>
        </div>
      </div>
    </>
  );
}

/** In the sidebar: the same notice as a short line above the tools. */
function SideNotice() {
  const { error } = useApp();
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine, () => true);
  if (online && error !== NETWORK_ERROR) return null;
  return (
    <p className="flex items-start gap-2.5 px-3 pb-2 text-[13px] leading-snug text-ink-3" role="status">
      <span className="mt-[5px] h-[7px] w-[7px] shrink-0 rounded-full border border-ink-3" aria-hidden />
      <span>
        {online ? "Server cavab vermir." : "Bağlantı yoxdur."}{" "}
        <button className="hit text-ink underline decoration-line-strong underline-offset-4" onClick={() => location.reload()}>
          Yenilə
        </button>
      </span>
    </p>
  );
}

/** One quiet line under the bar when the device is offline or the server stopped answering. */
function ConnectionNotice() {
  const { error } = useApp();
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine, () => true);
  const unreachable = error === NETWORK_ERROR;
  if (online && !unreachable) return null;
  return (
    <div className="border-t border-line" role="status">
      <div className="px-page mx-auto flex min-h-11 max-w-[1440px] items-center justify-between gap-4 py-1.5 text-[13.5px] text-ink-3">
        <span className="flex items-center gap-2.5">
          <span className="h-[7px] w-[7px] shrink-0 rounded-full border border-ink-3" aria-hidden />
          {online ? "Server cavab vermir: məlumat yenilənmir." : "Bağlantı yoxdur: yeni məlumat gəlmir."}
        </span>
        <button className="eyebrow hit shrink-0 text-ink hover:text-ink-2" onClick={() => location.reload()}>
          Yenilə
        </button>
      </div>
    </div>
  );
}

function AccountMenu({ side = false }: { side?: boolean }) {
  const { me, setUser, summary, analyses, analysisId, setAnalysis, removeAnalysis } = useApp();
  const [open, setOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("pointerdown", close);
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
    <div className={side ? "relative min-w-0 flex-1" : "lg:relative"} ref={ref}>
      <button
        onClick={() => setOpen((v) => !v)}
        className={cx("flex items-center text-ink", side ? "h-11 w-full gap-3 px-1 text-left hover:text-ink-2" : "")}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Rol: ${ROLE_LABEL[me.role]}`}
      >
        {/* The font sits high in its line box, and tracking adds space after the last letter: padding re-centres it */}
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-line-strong pt-[4px] pl-[2px] text-[12px] leading-none tracking-[0.1em] hover:border-ink lg:h-10 lg:w-10">
          {initials}
        </span>
        {side && (
          <span className="min-w-0">
            <span className="block truncate text-[14px]">{ROLE_LABEL[me.role]}</span>
            <span className="block truncate text-[12px] text-ink-4">Rolu dəyiş</span>
          </span>
        )}
      </button>
      {open && (
        <div
          className={cx(
            "absolute overflow-y-auto border border-line-strong bg-panel shadow-[var(--shadow-pop)]",
            side
              ? "bottom-[calc(100%+8px)] left-0 max-h-[calc(100dvh-120px)] w-[340px]"
              : "inset-x-4 top-[calc(100%+4px)] max-h-[calc(100dvh-var(--header-h,64px)-16px)] sm:left-auto sm:w-[360px] lg:right-0 lg:top-[52px]",
          )}
          role="menu"
        >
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
                {num(summary.series.length)} saat
              </p>
              {(me.role === "engineer" || me.role === "analyst") && analysisId && (
                <p className="pt-1">
                  {confirmDelete ? (
                    <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
                      <span className="text-ink-3">Bu təhlil serverdən silinsin?</span>
                      <button
                        className="eyebrow hit text-mercan hover:text-ink"
                        onClick={async () => {
                          setConfirmDelete(false);
                          setOpen(false);
                          await removeAnalysis(analysisId);
                        }}
                      >
                        Bəli, sil
                      </button>
                      <button className="eyebrow hit text-ink-3 hover:text-ink" onClick={() => setConfirmDelete(false)}>
                        Xeyr
                      </button>
                    </span>
                  ) : (
                    <button className="eyebrow hit text-ink-3 underline decoration-line-strong underline-offset-4 hover:text-ink" onClick={() => setConfirmDelete(true)}>
                      Bu təhlili sil
                    </button>
                  )}
                </p>
              )}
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
