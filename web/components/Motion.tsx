"use client";

import { usePathname } from "next/navigation";
import { useCountUp, useInView } from "@/lib/motion";
import { num } from "@/lib/format";

/** Rises into place the first time it is seen. `delay` in ms staggers siblings. */
export function Reveal({ children, delay = 0, className = "", as: Tag = "div" }: { children: React.ReactNode; delay?: number; className?: string; as?: "div" | "section" }) {
  const [ref, seen] = useInView<HTMLDivElement>(0.12);
  return (
    <Tag ref={ref} className={`reveal ${seen ? "is-in" : ""} ${className}`} style={{ animationDelay: `${delay}ms` }}>
      {children}
    </Tag>
  );
}

/** A number that counts up when it comes into view, in Azerbaijani format. */
export function CountUp({ value, digits = 0, suffix = "", duration = 1400 }: { value: number; digits?: number; suffix?: string; duration?: number }) {
  const [ref, seen] = useInView<HTMLSpanElement>(0.3);
  const v = useCountUp(value, seen, duration);
  return (
    <span ref={ref} className="num">
      {num(v, digits)}
      {suffix}
    </span>
  );
}

/** Soft fade between pages. */
export function PageFade({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  return (
    <div key={path} className="motion-fade">
      {children}
    </div>
  );
}
