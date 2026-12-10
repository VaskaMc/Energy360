"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { causeTitle } from "@/lib/causes";
import { day, num } from "@/lib/format";
import { cx } from "@/components/ui";
import { type Scene, weekday } from "./data";

const MONTHS = ["Yan", "Fev", "Mar", "Apr", "May", "İyn", "İyl", "Avq", "Sen", "Okt", "Noy", "Dek"];
const SPEEDS = [
  { id: "hour", label: "1 saat", perSec: 1 },
  { id: "day", label: "1 gün", perSec: 24 },
  { id: "week", label: "1 həftə", perSec: 168 },
] as const;

/** The player under the picture: play, step, the year by day and the day by hour side by side, and the hour's numbers.
 *  Keyboard on either track: ← → one hour, Shift + ← → one day, PageUp/PageDown one week. */
export function TimeBar({ scene, t, setT }: { scene: Scene; t: number; setT: (i: number) => void }) {
  const { series, episodes, excess } = scene;
  const n = series.length;
  const h = series[t];
  const ep = scene.epAt[t] >= 0 ? episodes[scene.epAt[t]] : null;
  const rank = useMemo(() => new Map([...episodes].sort((a, b) => b.excess_kwh - a.excess_kwh).map((e, i) => [e.ep_id, i + 1])), [episodes]);

  const days = useMemo(() => {
    const out: { actual: number; excess: number }[] = [];
    for (let i = 0; i < n; i += 24) {
      let a = 0;
      let x = 0;
      for (let k = i; k < Math.min(n, i + 24); k++) {
        a += series[k].actual;
        x += excess[k];
      }
      out.push({ actual: a, excess: x });
    }
    return out;
  }, [series, excess, n]);
  const maxDay = useMemo(() => Math.max(...days.map((d) => d.actual)), [days]);
  const months = useMemo(() => {
    const m: { i: number; label: string }[] = [];
    for (let d = 0; d < days.length; d++) {
      const ts = series[d * 24].timestamp;
      if (ts.slice(8, 10) === "01") m.push({ i: d, label: MONTHS[Number(ts.slice(5, 7)) - 1] });
    }
    return m;
  }, [days, series]);
  const jumps = useMemo(
    () =>
      [...episodes]
        .sort((a, b) => (rank.get(a.ep_id) ?? 0) - (rank.get(b.ep_id) ?? 0))
        .map((e) => {
          // the finding's biggest hour, so the jump lands where it shows
          let best = -1;
          for (let i = 0; i < n; i++) if (scene.epAt[i] >= 0 && episodes[scene.epAt[i]].ep_id === e.ep_id && (best < 0 || excess[i] > excess[best])) best = i;
          if (best < 0) best = Math.max(0, series.findIndex((s) => s.timestamp.slice(0, 10) === e.start_date));
          return { e, i: best };
        }),
    [episodes, rank, n, scene.epAt, excess, series],
  );

  // play
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]["id"]>("hour");
  const tRef = useRef(t);
  useEffect(() => {
    tRef.current = t;
  }, [t]);
  useEffect(() => {
    if (!playing) return;
    const per = SPEEDS.find((s) => s.id === speed)!.perSec;
    let raf = 0;
    let last = performance.now();
    let acc = 0;
    const step = (now: number) => {
      acc += ((now - last) / 1000) * per;
      last = now;
      if (acc >= 1) {
        const next = tRef.current + Math.floor(acc);
        acc -= Math.floor(acc);
        if (next >= n) {
          setPlaying(false);
          setT(n - 1);
          return;
        }
        setT(next);
      }
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, n, setT]);

  const clamp = (i: number) => Math.max(0, Math.min(n - 1, i));
  const onKey = (e: React.KeyboardEvent) => {
    const big = e.shiftKey ? 24 : 1;
    const map: Record<string, number> = { ArrowRight: big, ArrowLeft: -big, PageUp: 168, PageDown: -168 };
    if (e.key in map) {
      e.preventDefault();
      setT(clamp(t + map[e.key]));
    } else if (e.key === " ") {
      e.preventDefault();
      setPlaying((p) => !p);
    }
  };
  const drag = (e: React.PointerEvent<HTMLDivElement>, toIndex: (f: number) => number) => {
    const box = e.currentTarget.getBoundingClientRect();
    const set = (x: number) => setT(clamp(toIndex(Math.max(0, Math.min(0.9999, (x - box.left) / box.width)))));
    set(e.clientX);
    const move = (ev: PointerEvent) => set(ev.clientX);
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  const d0 = Math.floor(t / 24) * 24;
  const dayHours = series.slice(d0, d0 + 24);
  const dayMax = Math.max(...dayHours.map((x) => Math.max(x.actual, x.baseline)), 1);
  const over = excess[t];
  const stepBtn = "flex h-10 w-9 items-center justify-center text-ink-3 transition-colors hover:text-ink";

  return (
    <div className="border-t border-line pt-4">
      {/* row 1: play, the hour, its numbers */}
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={() => setPlaying((p) => !p)}
            aria-label={playing ? "Dayandır" : "Oynat"}
            className="mr-2 flex h-10 w-10 items-center justify-center border border-line-strong text-ink transition-colors hover:border-fill hover:bg-fill hover:text-fill-text"
          >
            {playing ? (
              <svg width="12" height="14" viewBox="0 0 12 14" aria-hidden>
                <rect x="1" y="1" width="3.5" height="12" fill="currentColor" />
                <rect x="7.5" y="1" width="3.5" height="12" fill="currentColor" />
              </svg>
            ) : (
              <svg width="12" height="14" viewBox="0 0 12 14" aria-hidden>
                <path d="M2 1 L11 7 L2 13 Z" fill="currentColor" />
              </svg>
            )}
          </button>
          <button type="button" className={stepBtn} onClick={() => setT(clamp(t - 1))} aria-label="Bir saat geri">
            ‹
          </button>
          <div className="min-w-[168px] text-center sm:min-w-[210px]">
            <p className="text-[17px] leading-tight text-ink">
              {day(h.timestamp, true)} <span className="num ml-1.5 text-[19px]">{h.timestamp.slice(11, 16)}</span>
            </p>
            <p className="text-[12.5px] text-ink-3">
              {weekday(h.timestamp)}
              {h.regime === "Qeyri-iş günü" ? " · qeyri-iş günü" : ""}
            </p>
          </div>
          <button type="button" className={stepBtn} onClick={() => setT(clamp(t + 1))} aria-label="Bir saat irəli">
            ›
          </button>
        </div>
        {/* fixed columns: the numbers change every hour while playing, the row must not move */}
        <dl className="ml-auto grid grid-cols-2 items-baseline gap-x-6 gap-y-1 text-[14px] sm:grid-cols-[150px_300px] sm:gap-x-8 xl:grid-cols-[96px_118px_262px_160px]">
          <div className="flex items-baseline gap-2 whitespace-nowrap">
            <dt className="text-ink-3">Hava</dt>
            <dd className="num text-ink">{num(h.temperature, 1)} °C</dd>
          </div>
          <div className="flex items-baseline gap-2 whitespace-nowrap">
            <dt className="text-ink-3">Binada</dt>
            <dd className="num text-ink">{num(h.occupancy)} nəfər</dd>
          </div>
          <div className="col-span-2 flex items-baseline gap-2 whitespace-nowrap xl:col-span-1">
            <dt className="text-ink-3">Sərf</dt>
            <dd className="num text-ink">
              {num(h.actual)} <span className="text-ink-3">/ gözlənilən {num(h.baseline)} kVt·saat</span>
            </dd>
          </div>
          <div className="flex items-baseline gap-2 whitespace-nowrap">
            <dt className="shrink-0 text-ink-3">Artıq sərf</dt>
            <dd className={cx("num", over > 0 ? "text-mercan" : "text-ink-4")}>{over > 0 ? `+${num(over)} kVt·saat` : "0 kVt·saat"}</dd>
          </div>
        </dl>
      </div>

      {/* row 2: the year by day | the day by hour */}
      <div className="mt-4 grid gap-x-8 gap-y-4 md:grid-cols-[1fr_300px]">
        <div>
          <div
            role="slider"
            tabIndex={0}
            aria-label="Gün"
            aria-valuemin={0}
            aria-valuemax={n - 1}
            aria-valuenow={t}
            aria-valuetext={`${day(h.timestamp, true)}, ${h.timestamp.slice(11, 16)}`}
            onKeyDown={onKey}
            onPointerDown={(e) => drag(e, (f) => Math.floor(f * days.length) * 24 + (t % 24))}
            className="relative h-[40px] cursor-ew-resize touch-none select-none outline-none focus-visible:outline-1 focus-visible:outline-offset-4 focus-visible:outline-line-strong"
          >
            <svg className="absolute inset-0 h-full w-full" viewBox={`0 0 ${days.length} 40`} preserveAspectRatio="none" aria-hidden>
              {days.map((d, i) => {
                const ha = (d.actual / maxDay) * 38;
                const hx = Math.min(ha, (d.excess / maxDay) * 38 * 4);
                return (
                  <g key={i}>
                    <rect x={i} y={40 - ha} width={0.72} height={ha} fill="var(--ink-4)" opacity={0.5} />
                    {hx > 0 && <rect x={i} y={40 - hx} width={0.72} height={hx} fill="var(--mercan)" />}
                  </g>
                );
              })}
            </svg>
            <div className="pointer-events-none absolute -bottom-1 -top-1 w-[2px] -translate-x-1/2 bg-ink" style={{ left: `${((Math.floor(t / 24) + 0.5) / days.length) * 100}%` }} />
          </div>
          <div className="relative mt-1.5 h-4 text-[11px] text-ink-4">
            {months.map((m) => (
              <span key={m.i} className="absolute" style={{ left: `${(m.i / days.length) * 100}%` }}>
                {m.label}
              </span>
            ))}
          </div>
        </div>
        <div>
          <div
            role="slider"
            tabIndex={0}
            aria-label="Saat"
            aria-valuemin={0}
            aria-valuemax={23}
            aria-valuenow={t % 24}
            aria-valuetext={h.timestamp.slice(11, 16)}
            onKeyDown={onKey}
            onPointerDown={(e) => drag(e, (f) => d0 + Math.floor(f * 24))}
            className="relative grid h-[40px] cursor-ew-resize touch-none select-none gap-px outline-none focus-visible:outline-1 focus-visible:outline-offset-4 focus-visible:outline-line-strong"
            style={{ gridTemplateColumns: "repeat(24, minmax(0, 1fr))" }}
          >
            {dayHours.map((x, k) => {
              const i = d0 + k;
              const ha = (x.actual / dayMax) * 100;
              const hb = (x.baseline / dayMax) * 100;
              const sel = i === t;
              return (
                <div key={k} className="relative h-full">
                  <div className="absolute inset-x-0 bottom-0" style={{ height: `${Math.min(ha, hb)}%`, background: sel ? "var(--ink)" : "var(--ink-4)", opacity: sel ? 0.9 : 0.5 }} />
                  {excess[i] > 0 && <div className="absolute inset-x-0 bg-mercan" style={{ bottom: `${hb}%`, height: `${Math.max(0, ha - hb)}%` }} />}
                  <div className="absolute inset-x-0 border-t border-ink-3" style={{ bottom: `${hb}%` }} />
                </div>
              );
            })}
          </div>
          <div className="mt-1.5 flex h-4 justify-between text-[11px] text-ink-4">
            {["00", "06", "12", "18", "23"].map((x) => (
              <span key={x} className="num">
                {x}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* row 3: the hour's finding; speed; jump to a finding */}
      <div className="mt-3 grid items-center gap-x-6 gap-y-2 text-[13px] text-ink-3 lg:grid-cols-[minmax(0,1fr)_auto_auto]">
        <p className="min-w-0 truncate text-[14px] text-ink-2">
          {ep ? (
            <>
              <span className="num text-mercan">{rank.get(ep.ep_id)}.</span> {causeTitle(ep.cause_class)}
              <span className="text-ink-3">
                {" "}
                · {ep.part_of_day} · {day(ep.start_date)} – {day(ep.end_date)}
              </span>
              <Link href={`/panel/?f=${ep.ep_id}`} className="hit ml-3 text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan">
                Sübuta bax
              </Link>
            </>
          ) : (
            <span className="text-ink-4">Bu saatda tapıntı yoxdur.</span>
          )}
        </p>
        <span className="flex items-center gap-3">
          Sürət:
          {SPEEDS.map((s) => (
            <button key={s.id} type="button" onClick={() => setSpeed(s.id)} className={cx("hit", speed === s.id ? "text-ink" : "hover:text-ink")} aria-pressed={speed === s.id}>
              {s.label}/san
            </button>
          ))}
        </span>
        <label className="flex items-center gap-2">
          <span className="shrink-0">Tapıntıya keç:</span>
          <select
            className="select h-8 w-full text-[13px] lg:w-[240px]"
            value=""
            onChange={(e) => {
              const j = jumps[Number(e.target.value)];
              if (j) setT(j.i);
            }}
          >
            <option value="">seçin</option>
            {jumps.map((j, k) => (
              <option key={j.e.ep_id} value={k}>
                {rank.get(j.e.ep_id)}. {causeTitle(j.e.cause_class)} · {day(j.e.start_date)}
              </option>
            ))}
          </select>
        </label>
      </div>
    </div>
  );
}
