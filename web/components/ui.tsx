"use client";

import { useEffect, useRef } from "react";
import { useInView } from "@/lib/motion";
import type { StatusKey } from "@/lib/causes";
import { STATUS } from "@/lib/causes";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
};

/** Hairline frame that fills on hover, spaced capitals. "primary" is the one solid plate a screen may have. */
export function Button({ variant = "secondary", size = "md", className, ...p }: BtnProps) {
  return (
    <button
      {...p}
      className={cx(
        "eyebrow inline-flex items-center justify-center gap-2.5 whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        size === "md" ? "h-11 px-6" : "h-9 px-4",
        variant === "primary" && "bg-fill text-fill-text hover:opacity-90",
        variant === "secondary" && "border border-line-strong text-ink hover:border-fill hover:bg-fill hover:text-fill-text",
        variant === "ghost" && "text-ink-3 hover:text-ink",
        variant === "danger" && "border border-line-strong text-danger hover:border-danger hover:bg-danger hover:text-fill-text",
        className,
      )}
    />
  );
}

export function Card({ className, children, ...p }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div {...p} className={cx("border border-line bg-surface", className)}>
      {children}
    </div>
  );
}

/** Kicker over a light title (ch4nges PageHeader). */
export function PageHeader({ kicker, title, sub, right }: { kicker: string; title: React.ReactNode; sub?: React.ReactNode; right?: React.ReactNode }) {
  return (
    <header className="mb-12 flex flex-wrap items-end justify-between gap-6">
      <div className="min-w-0">
        <p className="eyebrow flex items-center gap-4 text-ink-3">
          <span className="motion-draw-x h-px w-10 bg-mercan" aria-hidden />
          <span className="motion-fade" style={{ animationDelay: "250ms" }}>
            {kicker}
          </span>
        </p>
        <h1 className="display motion-rise mt-5 text-[44px] text-ink md:text-[56px]" style={{ animationDelay: "120ms" }}>
          {title}
        </h1>
        {sub && (
          <div className="motion-rise mt-4 max-w-[820px] text-[19px] font-light leading-[1.5] text-ink-2" style={{ animationDelay: "260ms" }}>
            {sub}
          </div>
        )}
      </div>
      {right}
    </header>
  );
}

export function SectionTitle({ title, hint, right }: { title: string; hint?: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h2 className="eyebrow text-ink-3">{title}</h2>
        {hint && <p className="mt-2 text-[15px] text-ink-3">{hint}</p>}
      </div>
      {right}
    </div>
  );
}

const TONE: Record<string, string> = {
  coral: "text-coral",
  info: "text-info",
  ok: "text-ok",
  muted: "text-ink-4",
  neutral: "text-ink-3",
};
const DOT: Record<string, string> = {
  coral: "bg-coral",
  info: "bg-info",
  ok: "bg-ok",
  muted: "bg-ink-4",
  neutral: "border border-ink-3 bg-transparent",
};

/** A status colour always comes with its word. */
export function StatusText({ status }: { status: StatusKey }) {
  const s = STATUS[status];
  return (
    <span className={cx("inline-flex items-center gap-2 text-[14px]", TONE[s.tone])}>
      <span className={cx("h-[7px] w-[7px] rounded-full", DOT[s.tone])} aria-hidden />
      {s.label}
    </span>
  );
}

export function Dialog({
  open,
  onClose,
  title,
  children,
  width = 580,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  width?: number;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      className="m-auto border border-line-strong bg-panel p-0 text-ink shadow-[var(--shadow-pop)] backdrop:bg-[var(--scrim)]"
      style={{ width: `min(${width}px, calc(100vw - 32px))` }}
    >
      <div className="flex items-center justify-between border-b border-line px-7 py-5">
        <h2 className="text-[20px] font-light">{title}</h2>
        <CloseButton onClick={onClose} />
      </div>
      <div className="px-7 py-6">{children}</div>
    </dialog>
  );
}

export function CloseButton({ onClick }: { onClick: () => void }) {
  return (
    <button onClick={onClick} className="flex h-10 w-10 items-center justify-center text-ink-3 hover:text-ink" aria-label="Bağla">
      <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" aria-hidden>
        <path d="M4.5 4.5l9 9M13.5 4.5l-9 9" />
      </svg>
    </button>
  );
}

export function Label({ children, htmlFor }: { children: React.ReactNode; htmlFor?: string }) {
  return (
    <label htmlFor={htmlFor} className="eyebrow mb-2 block text-ink-3">
      {children}
    </label>
  );
}

export function Empty({ title, body, action }: { title: string; body?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="border-y border-line py-20">
      <p className="eyebrow flex items-center gap-4 text-ink-3">
        <span className="h-px w-10 bg-mercan" aria-hidden />
        ENERGY360
      </p>
      <h1 className="display mt-5 text-[48px]">{title}</h1>
      {body && <p className="mt-4 max-w-[620px] text-[19px] font-light text-ink-2">{body}</p>}
      {action && <div className="mt-8">{action}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse bg-sunken", className)} />;
}

/** Underlined text tabs in spaced capitals. */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string }[];
}) {
  return (
    <div className="flex items-center gap-6" role="tablist">
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={cx(
            "eyebrow border-b pb-1.5 transition-colors",
            value === o.value ? "border-ink text-ink" : "border-transparent text-ink-4 hover:text-ink-2",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Notice({ tone = "warn", children }: { tone?: "warn" | "info" | "error"; children: React.ReactNode }) {
  return (
    <div
      className={cx(
        "border px-5 py-4 text-[15px]",
        tone === "warn" && "border-[color:var(--info)]/40 bg-warn-weak text-ink-2",
        tone === "info" && "border-line-strong bg-sunken text-ink-2",
        tone === "error" && "border-danger/50 bg-danger-weak text-ink",
      )}
    >
      {children}
    </div>
  );
}

/** Hairline meter with a 3 px fill. */
export function Meter({ value, tone = "waste" }: { value: number; tone?: "waste" | "ink" | "ok" }) {
  const [ref, seen] = useInView<HTMLDivElement>(0.4);
  return (
    <div ref={ref} className="relative h-[3px] bg-line" aria-hidden>
      <div
        className={cx("meter-fill absolute inset-y-0 left-0", tone === "waste" ? "bg-mercan" : tone === "ok" ? "bg-ok" : "bg-ink-2")}
        style={{ width: seen ? `${Math.max(0, Math.min(1, value)) * 100}%` : "0%" }}
      />
    </div>
  );
}
