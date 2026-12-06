import { cn } from "../lib/cn";

type Variant = "primary" | "secondary" | "ghost";

const variants: Record<Variant, string> = {
  primary: "bg-fill text-fill-text hover:opacity-90",
  secondary: "border border-line-strong text-text hover:bg-fill hover:text-fill-text hover:border-fill",
  ghost: "text-dim hover:text-text",
};

export function buttonClass(variant: Variant = "secondary", className?: string) {
  return cn(
    "inline-flex h-10 shrink-0 items-center justify-center gap-3 px-5 text-[11px] font-medium tracking-[0.18em] uppercase whitespace-nowrap transition-colors duration-150 select-none disabled:pointer-events-none disabled:opacity-40",
    variants[variant],
    className,
  );
}

/** A numbered section: hairline on top, small index, light title. */
export function Section({ index, title, aside, children, className }: { index: string; title: React.ReactNode; aside?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("border-t border-line pt-6", className)}>
      <header className="mb-6 flex flex-wrap items-baseline justify-between gap-x-8 gap-y-3">
        <div className="flex items-baseline gap-5">
          <span className="num text-[11px] text-faint">{index}</span>
          <h2 className="display text-[26px]">{title}</h2>
        </div>
        {aside && <div className="flex flex-wrap items-center gap-2">{aside}</div>}
      </header>
      {children}
    </section>
  );
}

/** Spec-sheet row: name left, value right, hairline below. */
export function Field({ name, children, mono = true }: { name: React.ReactNode; children: React.ReactNode; mono?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-6 border-b border-line py-2.5">
      <dt className="shrink-0 text-dim">{name}</dt>
      <dd className={cn("m-0 min-w-0 text-right", mono && "num text-[13px]")}>{children}</dd>
    </div>
  );
}

/** Three hairline steps; filled steps carry the level. The word sits beside it. */
export function Confidence({ level }: { level: string }) {
  const n = level === "yüksək" ? 3 : level === "orta" ? 2 : 1;
  return (
    <span className="inline-flex items-center gap-2">
      <span className="inline-flex gap-[3px]" aria-hidden>
        {[1, 2, 3].map((i) => (
          <span key={i} className={cn("h-[9px] w-[3px]", i <= n ? "bg-text" : "bg-line-strong")} />
        ))}
      </span>
      <span className="text-dim">{level}</span>
    </span>
  );
}

/** A hairline with a 3 px fill: share of the largest value. */
export function Meter({ value, max, tone = "var(--waste)" }: { value: number; max: number; tone?: string }) {
  return (
    <span className="relative block h-[3px] w-full bg-line" aria-hidden>
      <span className="absolute inset-y-0 left-0" style={{ width: `${Math.max(1, (100 * value) / max)}%`, background: tone }} />
    </span>
  );
}
