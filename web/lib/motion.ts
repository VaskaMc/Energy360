"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";

export function reducedMotion() {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/** True once the element has been on screen (stays true). */
export function useInView<T extends Element>(threshold = 0.2) {
  const ref = useRef<T>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return;
    if (reducedMotion() || typeof IntersectionObserver === "undefined") {
      setSeen(true);
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setSeen(true);
          io.disconnect();
        }
      },
      { threshold },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [seen, threshold]);
  return [ref, seen] as const;
}

/** Eased count from 0 to `to` once `start` is true. Until then it shows the final value, so a print, a
 *  full-page screenshot or anything not yet scrolled into view never reads 0. */
export function useCountUp(to: number, start: boolean, duration = 1400) {
  const [v, setV] = useState(to);
  // reset to 0 before the browser paints, so the final value does not flash before the count starts
  useLayoutEffect(() => {
    if (start && !reducedMotion()) setV(0);
    else setV(to);
  }, [to, start]);
  useEffect(() => {
    if (!start || reducedMotion()) return;
    let raf = 0;
    const t0 = performance.now();
    const tick = (t: number) => {
      const k = Math.min(1, (t - t0) / duration);
      const e = 1 - Math.pow(1 - k, 3);
      setV(to * e);
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [to, start, duration]);
  return v;
}

/** 0 → 1 over `duration` once `start` is true (for canvas intros). */
export function useProgress(start: boolean, duration = 1600) {
  const [p, setP] = useState(0);
  useEffect(() => {
    if (!start) return;
    if (reducedMotion()) {
      setP(1);
      return;
    }
    let raf = 0;
    const t0 = performance.now();
    const tick = (t: number) => {
      const k = Math.min(1, (t - t0) / duration);
      setP(k);
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [start, duration]);
  return p;
}
