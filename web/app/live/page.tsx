"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { del, download, get, post } from "@/lib/api";
import { approx, day, ordinal } from "@/lib/format";
import { inPart, isChronic } from "@/lib/series";
import { useApp } from "@/lib/store";
import type { Episode, Hour } from "@/lib/types";
import { Button, Card, Empty, Notice, PageHeader, Segmented, Skeleton, cx } from "@/components/ui";

/** GET /api/analyses/{id}/live (backend/forecast.py live_feed): the year as a meter would have sent it. */
interface LiveFeed {
  start: string;
  actual: number[];
  expected: (number | null)[]; // what the causal replay expected at that hour; null while it cannot judge
  temperature: number[];
  events: { hour: number; ep_id: number | null; kind: "cusum" | "chronic" }[];
  warmup_days: number;
  tariff: number;
}

const WINDOW = 7 * 24; // hours on the chart
const SILENT_AFTER = 2; // hours without data before "the meter went silent"
const STARTS = [
  { value: "2025-06-16", label: "İyun" },
  { value: "2025-01-15", label: "Yanvar" },
  { value: "2025-11-05", label: "Noyabr" },
];
const SPEEDS = [
  { value: "24", label: "1 gün/san" },
  { value: "168", label: "1 həftə/san" },
];

const hourOf = (ts: string) => ts.slice(11, 16);

/** GET /api/telegram (backend/telegram.py): off unless the server has a bot token. */
interface TgStatus {
  enabled: boolean;
  bot?: string;
  linked: boolean;
}
type Raised = { hour: number; ep: Episode | null; kind: string };
const alertKey = (r: Raised) => `${r.hour}-${r.ep?.ep_id ?? "x"}`;

export default function LivePage() {
  const { analysisId, summary, episodes, loading } = useApp();
  const [feed, setFeed] = useState<LiveFeed | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [start, setStart] = useState(STARTS[0].value);
  const [speed, setSpeed] = useState(SPEEDS[0].value);
  const [cursor, setCursor] = useState(0); // fractional hour index: "now"
  const [playing, setPlaying] = useState(false);
  const [silentAt, setSilentAt] = useState<number | null>(null);
  const raf = useRef(0);
  const [tg, setTg] = useState<TgStatus | null>(null);
  const [tgAuto, setTgAuto] = useState(true);
  const [tgSent, setTgSent] = useState<Record<string, "sending" | "sent" | "error">>({});
  const tgSeen = useRef(new Set<string>());

  useEffect(() => {
    get<TgStatus>("/api/telegram")
      .then(setTg)
      .catch(() => setTg(null));
  }, []);
  // after "Telegramı qoş" the user presses Start in Telegram: check until the chat is linked (2 minutes at most)
  const waitLink = () => {
    let n = 0;
    const t = setInterval(() => {
      get<TgStatus>("/api/telegram")
        .then((s) => {
          setTg(s);
          if (s.linked || ++n > 60) clearInterval(t);
        })
        .catch(() => clearInterval(t));
    }, 2000);
  };
  const linkTg = async () => {
    const w = window.open("", "_blank");
    try {
      const { url } = await post<{ url: string }>("/api/telegram/link");
      if (w) w.location.href = url;
      else window.location.href = url;
      waitLink();
    } catch {
      w?.close();
    }
  };
  const unlinkTg = async () => {
    await del("/api/telegram/link").catch(() => undefined);
    setTg((s) => (s ? { ...s, linked: false } : s));
  };

  useEffect(() => {
    if (!analysisId) return;
    get<LiveFeed>(`/api/analyses/${analysisId}/live`)
      .then((f) => {
        setFeed(f);
        setErr(null);
      })
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [analysisId]);

  const series = useMemo(() => summary?.series ?? [], [summary]);
  const startIdx = useMemo(() => Math.max(0, series.findIndex((h) => h.timestamp.startsWith(start))), [series, start]);

  // a new start date rewinds the clock
  useEffect(() => {
    setCursor(startIdx);
    setSilentAt(null);
    tgSeen.current = new Set();
    setTgSent({});
  }, [startIdx]);

  useEffect(() => {
    if (!playing || !series.length) return;
    let last = performance.now();
    const tick = (t: number) => {
      const dt = (t - last) / 1000;
      last = t;
      setCursor((c) => {
        const next = c + dt * Number(speed);
        if (next >= series.length - 1) {
          setPlaying(false);
          return series.length - 1;
        }
        return next;
      });
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf.current);
  }, [playing, speed, series.length]);

  if (loading) return <Skeleton className="h-[480px] w-full" />;
  if (!summary || !analysisId)
    return <Empty title="Canlı rejim üçün təhlil lazımdır" body="Əvvəlcə sayğac faylını yükləyin və ya demo məlumatını açın." />;

  const now = Math.floor(cursor);
  const h = series[now];
  const silent = silentAt !== null && now - silentAt >= SILENT_AFTER;
  const received = silentAt === null ? now : Math.min(now, silentAt);
  const warm = feed ? (now - 0) / 24 < feed.warmup_days : false;
  const byId = new Map(episodes.map((e) => [e.ep_id, e]));

  // alerts raised so far, one card per finding (later bursts of the same finding only keep it open)
  const raised: Raised[] = [];
  const seen = new Set<number>();
  for (const ev of feed?.events ?? []) {
    if (ev.hour > received) break;
    if (ev.ep_id !== null) {
      if (seen.has(ev.ep_id)) continue;
      seen.add(ev.ep_id);
    }
    const ep = ev.ep_id !== null ? (byId.get(ev.ep_id) ?? null) : null;
    // a finding that ended long before "now" is closed: keep only what is open or ended in the last 3 days
    if (ep && h && ep.end_date < day3Before(h.timestamp)) continue;
    if (!ep && now - ev.hour > 72) continue;
    raised.push({ hour: ev.hour, ep, kind: ev.kind });
  }
  const open = raised.length + (silent ? 1 : 0);

  const sendTg = (r: Raised) => {
    if (!r.ep || !feed) return;
    const k = alertKey(r);
    const n = cardNumbers(r, series, feed, now);
    setTgSent((m) => ({ ...m, [k]: "sending" }));
    post(`/api/analyses/${analysisId}/episodes/${r.ep.ep_id}/telegram`, { when: n.when, lost_azn: n.lost, week_azn: n.week })
      .then(() => setTgSent((m) => ({ ...m, [k]: "sent" })))
      .catch(() => setTgSent((m) => ({ ...m, [k]: "error" })));
  };
  // new alerts go to Telegram by themselves while the replay plays (each once per run)
  const tgOn = !!tg?.linked && tgAuto;
  if (tgOn && playing) {
    for (const r of raised) {
      const k = alertKey(r);
      if (r.ep && !tgSeen.current.has(k)) {
        tgSeen.current.add(k);
        queueMicrotask(() => sendTg(r));
      }
    }
    if (silent && silentAt !== null && !tgSeen.current.has(`silent-${silentAt}`)) {
      tgSeen.current.add(`silent-${silentAt}`);
      queueMicrotask(() => post(`/api/analyses/${analysisId}/telegram/silent`, { hours: SILENT_AFTER }).catch(() => undefined));
    }
  }

  return (
    <div>
      <PageHeader
        title="Canlı rejim."
        sub="Sanki sayğac məlumatı indi göndərir: Energy360 hər saat yalnız keçmişi görür və itki başlayanda xəbər verir. Bu, simulyasiyadır: yüklənmiş il saat-saat oynadılır."
      />

      {err && <Notice tone="error">{err}</Notice>}

      <Card className="p-5 sm:p-7">
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div aria-live="polite">
            <p className="numeral text-[34px] leading-none sm:text-[44px]">{h ? `${day(h.timestamp, true)}, ${hourOf(h.timestamp)}` : "–"}</p>
            <p className={cx("mt-3 flex items-center gap-2.5 text-[17px]", open ? "text-mercan" : warm ? "text-ink-3" : "text-ok")}>
              <span className={cx("h-[9px] w-[9px] rounded-full", open ? "motion-pulse bg-mercan" : warm ? "bg-ink-4" : "bg-ok")} aria-hidden />
              {silent
                ? "Sayğac susur: məlumat gəlmir"
                : open
                  ? `${open} aktiv siqnal`
                  : warm
                    ? `Model öyrənir: ilk ${feed?.warmup_days ?? 14} gün siqnal vermir`
                    : "Hər şey normaldır"}
              {h && <span className="text-[14px] text-ink-3">· {Math.round(h.temperature)} °C</span>}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Segmented value={start} onChange={(v) => setStart(v)} options={STARTS} />
            <Segmented value={speed} onChange={(v) => setSpeed(v)} options={SPEEDS} />
            <Button variant="primary" onClick={() => setPlaying((p) => !p)} disabled={!feed}>
              {playing ? "Dayandır" : now > startIdx ? "Davam et" : "Başlat"}
            </Button>
            <Button onClick={() => setSilentAt(silentAt === null ? now : null)} disabled={!feed}>
              {silentAt === null ? "Sayğacı söndür" : "Sayğacı qaytar"}
            </Button>
          </div>
        </div>

        <div className="mt-6">
          {feed ? <LiveChart series={series} feed={feed} now={now} received={received} raised={raised} /> : <Skeleton className="h-[300px] w-full" />}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 text-[13px] text-ink-3">
          <span className="flex items-center gap-2">
            <span className="h-[2px] w-4 bg-ink" aria-hidden />
            sayğac
          </span>
          <span className="flex items-center gap-2">
            <span className="h-0 w-4 border-t-2 border-dashed" style={{ borderColor: "var(--buta)" }} aria-hidden />
            gözlənilən (yalnız keçmişdən öyrənilib)
          </span>
          <span className="flex items-center gap-2">
            <span className="h-[7px] w-3 bg-mercan" aria-hidden />
            siqnaldan sonrakı itki
          </span>
        </div>
      </Card>

      {tg?.enabled && (
        <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-3 text-[15px] text-ink-2">
          {tg.linked ? (
            <>
              <label className="flex cursor-pointer items-center gap-2.5">
                <input type="checkbox" className="h-4 w-4 accent-[var(--mercan)]" checked={tgAuto} onChange={(e) => setTgAuto(e.target.checked)} />
                Yeni siqnalları Telegrama göndər
              </label>
              <button type="button" className="hit text-[14px] text-ink-3 underline decoration-line-strong underline-offset-4 hover:text-ink" onClick={unlinkTg}>
                Telegramdan ayır
              </button>
            </>
          ) : (
            <>
              <span>Siqnalları telefonda alın: texnik yerində baxıb düymə ilə təsdiqləyir.</span>
              <Button size="sm" onClick={linkTg}>
                Telegramı qoş
              </Button>
            </>
          )}
        </div>
      )}

      <section className="mt-10" aria-labelledby="alerts-title">
        <h2 id="alerts-title" className="text-[24px] font-light sm:text-[26px]">
          Siqnallar
        </h2>
        {open === 0 ? (
          <p className="mt-3 text-[16px] text-ink-3">{now > startIdx ? "Hələ siqnal yoxdur." : "Başlat düyməsini basın: il seçdiyiniz tarixdən oynamağa başlayır."}</p>
        ) : (
          <ol className="mt-5 grid gap-5 lg:grid-cols-2">
            {silent && silentAt !== null && (
              <li className="border border-mercan/60 bg-panel p-5 sm:p-6">
                <p className="text-[19px] text-ink">Sayğac {now - silentAt} saatdır məlumat göndərmir.</p>
                <p className="mt-2 text-[15px] text-ink-2">Rabitəni və sayğacın qidalanmasını yoxlayın. Bu müddətdə itki görünmür.</p>
              </li>
            )}
            {raised.map((r) => (
              <AlertCard
                key={alertKey(r)}
                r={r}
                series={series}
                feed={feed!}
                now={now}
                analysisId={analysisId}
                tg={tg?.linked ? (tgSent[alertKey(r)] ?? "idle") : null}
                onTg={() => sendTg(r)}
              />
            ))}
          </ol>
        )}
      </section>

      <p className="mt-12 max-w-[820px] text-[15px] leading-relaxed text-ink-3">
        Real binada: əsas sayğaca qoşulan sıxac (təxminən 100–330 $) hər 1–15 dəqiqədə məlumat göndərir, Energy360 hər saat yenidən yoxlayır və
        siqnalı məsul şəxsə çatdırır. Bu səhifə həmin işi yüklənmiş fayl üzərində göstərir; siqnallar Proqnoz səhifəsindəki erkən xəbərdarlıqla eynidir.
      </p>
    </div>
  );
}

function day3Before(ts: string) {
  const d = new Date(ts.slice(0, 10) + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() - 3);
  return d.toISOString().slice(0, 10);
}

/** What an alert card says: when it fired, what the problem has cost so far (AZN), what a week of waiting costs. */
function cardNumbers(r: Raised, series: Hour[], feed: LiveFeed, now: number) {
  const ep = r.ep!;
  const at = series[r.hour];
  // only hours the model could judge count
  const hrs = epHours(series, ep, now);
  let lost = 0;
  for (const i of hrs) {
    const e = feed.expected[i];
    if (e !== null) lost += Math.max(0, feed.actual[i] - e);
  }
  const days = Math.max(1, new Set(hrs.map((i) => series[i].timestamp.slice(0, 10))).size);
  const today = series[Math.min(now, series.length - 1)].timestamp.slice(0, 10);
  const dayN = Math.max(1, Math.round((Date.parse(today) - Date.parse(ep.start_date)) / 86400000) + 1);
  const yearLong = isChronic(ep);
  let week = (lost / days) * 7 * feed.tariff;
  if (yearLong) {
    // the replay slowly learns a year-long uplift as "normal"; use the engine's estimate spread over its span
    const span = Math.max(1, Math.round((Date.parse(ep.end_date) - Date.parse(ep.start_date)) / 86400000) + 1);
    lost = (ep.excess_kwh * Math.min(dayN, span)) / span;
    week = (ep.excess_kwh / span) * 7 * feed.tariff;
  }
  // the day of the problem when the alarm fired (as the PDF's "Erkən siqnal: 3-cü gün"), not the replay's today
  const lead = at ? (Date.parse(at.timestamp.slice(0, 19)) - Date.parse(`${ep.start_date}T00:00:00`)) / 86400000 : 0;
  const when = `${at ? `${day(at.timestamp, true)}, ${hourOf(at.timestamp)}` : ""} · ${yearLong ? "ilin əvvəlindən davam edir" : `problemin ${ordinal(Math.max(1, Math.floor(lead) + 1))} günü`}`;
  return { lost: lost * feed.tariff, week, when };
}

/** Hours of a finding from its start up to `upto`: where its excess is counted. */
function epHours(series: Hour[], ep: Episode, upto: number) {
  const out: number[] = [];
  for (let i = 0; i <= upto && i < series.length; i++) {
    const d = series[i].timestamp.slice(0, 10);
    if (d < ep.start_date || d > ep.end_date) continue;
    if (inPart(ep.part_of_day, series[i])) out.push(i);
  }
  return out;
}

function AlertCard({
  r,
  series,
  feed,
  now,
  analysisId,
  tg,
  onTg,
}: {
  r: Raised;
  series: Hour[];
  feed: LiveFeed;
  now: number;
  analysisId: string;
  tg: "idle" | "sending" | "sent" | "error" | null; // null: Telegram not linked
  onTg: () => void;
}) {
  const at = series[r.hour];
  if (!r.ep)
    return (
      <li className="border border-line bg-panel p-5 sm:p-6">
        <p className="text-[14px] text-ink-3">{at ? `${day(at.timestamp, true)}, ${hourOf(at.timestamp)}` : ""}</p>
        <p className="mt-2 text-[19px] text-ink">Sərf gözləniləndən yüksəkdir, səbəb hələ bəlli deyil.</p>
        <p className="mt-2 text-[15px] text-ink-2">Yerində yoxlayın: tədbir, təmir və ya avadanlıq ayarı ola bilər.</p>
      </li>
    );
  const ep = r.ep;
  const p = ep.plain;
  const { lost, week, when } = cardNumbers(r, series, feed, now);
  return (
    <li className="border border-mercan/60 bg-panel p-5 sm:p-6">
      <p className="text-[14px] text-ink-3">
        Siqnal: {when}
      </p>
      <p className="mt-2 text-[19px] leading-snug text-ink">{p?.what ?? ep.cause}</p>
      {p && p.steps[0] && (
        <p className="mt-3 text-[15px] text-ink-2">
          <span className="text-ink-3">Nə etməli: </span>
          {p.steps[0]}
        </p>
      )}
      {p?.who && <p className="mt-1 text-[14px] text-ink-3">İcraçı: {p.who}</p>}
      <p className="mt-3 text-[16px] text-ink">
        İndiyədək ≈ <span className="text-mercan">{approx(lost)} AZN</span> itib. Gözləsəniz, hər həftə ≈{" "}
        <span className="text-mercan">{approx(week)} AZN</span>.
      </p>
      <p className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-[14px]">
        <Link href={`/?f=${ep.ep_id}`} className="hit text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan">
          Tapıntını aç
        </Link>
        <button
          type="button"
          className="hit text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan"
          onClick={() => download(`/api/analyses/${analysisId}/episodes/${ep.ep_id}/work-order.pdf`, `Energy360-is-tapsirigi-${ep.ep_id}.pdf`)}
        >
          İş tapşırığı (PDF)
        </button>
        {tg && (
          <button
            type="button"
            disabled={tg === "sending"}
            className="hit text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan disabled:opacity-50"
            onClick={onTg}
          >
            {tg === "sent" ? "Telegrama göndərildi" : tg === "error" ? "Göndərilmədi, yenidən" : tg === "sending" ? "Göndərilir…" : "Telegrama göndər"}
          </button>
        )}
      </p>
    </li>
  );
}

/** Runs of consecutive caught hours with a judged expectation: each becomes one filled area. */
function areas(idx: number[], caught: Set<number>, received: number, feed: LiveFeed) {
  const out: number[][] = [];
  let run: number[] = [];
  for (const i of idx) {
    if (caught.has(i) && i <= received && feed.expected[i] !== null) run.push(i);
    else if (run.length) {
      out.push(run);
      run = [];
    }
  }
  if (run.length) out.push(run);
  return out.filter((r) => r.length > 1);
}

/** The last 7 days up to "now": meter, causal expectation, and the excess after an alarm in mərcan. */
function LiveChart({
  series,
  feed,
  now,
  received,
  raised,
}: {
  series: Hour[];
  feed: LiveFeed;
  now: number;
  received: number;
  raised: { hour: number; ep: Episode | null }[];
}) {
  const W = 1000;
  const H = 300;
  const pad = { l: 8, r: 8, t: 10, b: 10 };
  const from = Math.max(0, now - WINDOW + 1);
  const idx = Array.from({ length: now - from + 1 }, (_, k) => from + k);
  let max = 1;
  for (const i of idx) {
    max = Math.max(max, feed.actual[i] ?? 0, feed.expected[i] ?? 0);
  }
  max *= 1.1;
  const x = (i: number) => pad.l + ((i - (now - WINDOW + 1)) / (WINDOW - 1)) * (W - pad.l - pad.r);
  const y = (v: number) => pad.t + (1 - v / max) * (H - pad.t - pad.b);
  // hours after an alarm, inside that finding's span: shaded as caught waste
  const caught = new Set<number>();
  for (const r of raised) {
    if (!r.ep) continue;
    for (const i of idx) {
      const d = series[i].timestamp.slice(0, 10);
      if (i >= r.hour && d >= r.ep.start_date && d <= r.ep.end_date && inPart(r.ep.part_of_day, series[i])) caught.add(i);
    }
  }
  const path = (vals: (number | null)[], upto: number) => {
    let d = "";
    let pen = false;
    for (const i of idx) {
      const v = vals[i];
      if (i > upto || v === null || v === undefined) {
        pen = false;
        continue;
      }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    }
    return d;
  };
  const days = idx.filter((i) => series[i].timestamp.slice(11, 13) === "00");
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-[240px] w-full sm:h-[300px]" role="img" aria-label="Son 7 gün: sayğac və gözlənilən sərf">
        {days.map((i) => (
          <line key={i} x1={x(i)} x2={x(i)} y1={pad.t} y2={H - pad.b} stroke="var(--line)" strokeWidth={1} vectorEffect="non-scaling-stroke" />
        ))}
        {areas(idx, caught, received, feed).map((run, k) => (
          <path
            key={k}
            d={
              run.map((i, j) => `${j ? "L" : "M"}${x(i).toFixed(1)},${y(Math.max(feed.actual[i], feed.expected[i] as number)).toFixed(1)}`).join("") +
              [...run].reverse().map((i) => `L${x(i).toFixed(1)},${y(feed.expected[i] as number).toFixed(1)}`).join("") +
              "Z"
            }
            fill="var(--mercan)"
            opacity={0.5}
          />
        ))}
        <path d={path(feed.expected, now)} fill="none" stroke="var(--buta)" strokeWidth={2} strokeDasharray="6 5" vectorEffect="non-scaling-stroke" />
        <path d={path(feed.actual, received)} fill="none" stroke="var(--ink)" strokeWidth={2} vectorEffect="non-scaling-stroke" />
      </svg>
      <div className="mt-1 flex justify-between text-[12.5px] text-ink-4">
        {days.slice(-7).map((i) => (
          <span key={i}>{day(series[i].timestamp)}</span>
        ))}
      </div>
    </div>
  );
}
