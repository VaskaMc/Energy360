"use client";

import { useEffect, useRef } from "react";
import type { StatusKey } from "@/lib/causes";
import { STATUS } from "@/lib/causes";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
};

export function Button({ variant = "secondary", size = "md", className, ...p }: BtnProps) {
  return (
    <button
      {...p}
      className={cx(
        "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-[var(--radius-control)] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "md" ? "h-[38px] px-4 text-[14px]" : "h-8 px-3 text-[13px]",
        variant === "primary" && "bg-accent text-white hover:bg-accent-strong",
        variant === "secondary" && "border border-line-strong bg-surface text-ink hover:bg-sunken",
        variant === "ghost" && "text-ink-2 hover:bg-sunken hover:text-ink",
        variant === "danger" && "border border-waste-line bg-surface text-waste hover:bg-waste-weak",
        className,
      )}
    />
  );
}

export function Card({ className, children, ...p }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div {...p} className={cx("rounded-[var(--radius-card)] border border-line bg-surface", className)}>
      {children}
    </div>
  );
}

export function SectionTitle({ title, hint, right }: { title: string; hint?: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="text-[17px] font-semibold leading-tight text-ink">{title}</h2>
        {hint && <p className="mt-1 text-[13.5px] text-ink-3">{hint}</p>}
      </div>
      {right}
    </div>
  );
}

const TONE: Record<string, string> = {
  ok: "text-ok",
  warn: "text-warn",
  muted: "text-ink-4",
  neutral: "text-ink-3",
};

const DOT: Record<string, string> = {
  ok: "bg-ok",
  warn: "bg-warn",
  muted: "bg-ink-4",
  neutral: "border border-ink-4 bg-transparent",
};

export function StatusText({ status }: { status: StatusKey }) {
  const s = STATUS[status];
  return (
    <span className={cx("inline-flex items-center gap-1.5 text-[13px] font-medium", TONE[s.tone])}>
      <span className={cx("h-2 w-2 rounded-full", DOT[s.tone])} aria-hidden />
      {s.label}
    </span>
  );
}

export function Dialog({
  open,
  onClose,
  title,
  children,
  width = 560,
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
      className="m-auto rounded-[var(--radius-card)] border border-line bg-surface p-0 text-ink shadow-[var(--shadow-pop)] backdrop:bg-[rgb(16_24_40/0.35)]"
      style={{ width: `min(${width}px, calc(100vw - 32px))` }}
    >
      <div className="flex items-center justify-between border-b border-line px-6 py-4">
        <h2 className="text-[16px] font-semibold">{title}</h2>
        <button onClick={onClose} className="rounded-md p-1 text-ink-3 hover:bg-sunken hover:text-ink" aria-label="Bağla">
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
            <path d="M4.5 4.5l9 9M13.5 4.5l-9 9" />
          </svg>
        </button>
      </div>
      <div className="px-6 py-5">{children}</div>
    </dialog>
  );
}

export function Label({ children, htmlFor }: { children: React.ReactNode; htmlFor?: string }) {
  return (
    <label htmlFor={htmlFor} className="mb-1.5 block text-[13px] font-medium text-ink-2">
      {children}
    </label>
  );
}

export function Empty({ title, body, action }: { title: string; body?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <Card className="px-8 py-14 text-center">
      <h2 className="text-[18px] font-semibold">{title}</h2>
      {body && <p className="mx-auto mt-2 max-w-[520px] text-ink-3">{body}</p>}
      {action && <div className="mt-6 flex justify-center">{action}</div>}
    </Card>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-md bg-line/70", className)} />;
}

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
    <div className="inline-flex rounded-[var(--radius-control)] border border-line-strong bg-sunken p-0.5" role="tablist">
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={cx(
            "h-8 rounded-[7px] px-3 text-[13px] font-medium transition-colors",
            value === o.value ? "bg-surface text-ink shadow-[0_1px_2px_rgb(16_24_40/0.08)]" : "text-ink-3 hover:text-ink",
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
        "rounded-[var(--radius-control)] border px-4 py-3 text-[14px]",
        tone === "warn" && "border-[#fedf89] bg-warn-weak text-[#93370d]",
        tone === "info" && "border-[#c7d7fe] bg-accent-weak text-accent-strong",
        tone === "error" && "border-waste-line bg-waste-weak text-[#912018]",
      )}
    >
      {children}
    </div>
  );
}
