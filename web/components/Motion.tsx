"use client";

import { usePathname } from "next/navigation";
import { useInView } from "@/lib/motion";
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

/** A number in Azerbaijani format. (It used to count up when seen; numbers now show at once.) */
export function CountUp({ value, digits = 0, suffix = "" }: { value: number; digits?: number; suffix?: string; duration?: number }) {
  return (
    <span className="num">
      {num(value, digits)}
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
