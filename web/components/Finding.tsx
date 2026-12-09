"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { download, get, post } from "@/lib/api";
import { causeTitle, rankedCauses, statusOf } from "@/lib/causes";
import { alarmDay, approx, azn, day, daysBetween, ewReason, kwh, num, period } from "@/lib/format";
import { findingDaily, hoursBetween, isChronic, shiftDate } from "@/lib/series";
import { exposureKwh, recurrence } from "@/lib/recurrence";
import { useApp } from "@/lib/store";
import type { EarlyWarning, Episode, EpisodeDetail, Hour } from "@/lib/types";
import { DetailChart, Legend, Spark, CHART } from "./charts";
import { InterventionSection } from "./Intervention";
import { Button, CloseButton, Notice, StatusText, cx } from "./ui";

type EW = EarlyWarning["items"][number];

export function FindingRow({
  e,
  rank,
  tariff,
  series,
  ew,
  active,
  onOpen,
}: {
  e: Episode;
  rank: number;
  tariff: number;
  series: Hour[];
  ew?: EW;
  active: boolean;
  onOpen: () => void;
}) {
  const daily = useMemo(() => findingDaily(series, e).map((d) => d.v), [series, e]);
  const top = rankedCauses(e)[0];
  const chronic = isChronic(e);
  return (
    <button
      onClick={onOpen}
      className={cx(
        "group grid w-full grid-cols-[36px_1fr_auto] items-center gap-4 border-b border-line px-5 py-4 text-left transition-colors last:border-b-0 hover:bg-sunken",
        active && "bg-accent-weak/60",
      )}
    >
      <span className="flex h-7 w-7 items-center justify-center rounded-full border border-waste-line bg-waste-weak text-[12.5px] font-semibold text-waste">
        {rank}
      </span>
      <span className="min-w-0">
        <span className="block truncate text-[19px] font-light text-ink">{causeTitle(e.cause_class)}</span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-ink-3">
          <span>{period(e.start_date, e.end_date)}</span>
          <span className="text-ink-4">·</span>
          <span>{e.part_of_day}</span>
          {top.p && e.causes?.length ? (
            <>
              <span className="text-ink-4">·</span>
              <span>ehtimal {num(top.p * 100)} %</span>
            </>
          ) : null}
          {ew?.lead_days != null && !chronic && (
            <>
              <span className="text-ink-4">·</span>
              <span className="text-accent">siqnal {alarmDay(ew.lead_days)}</span>
            </>
          )}
          <span className="text-ink-4">·</span>
          <StatusText status={statusOf(e)} />
        </span>
      </span>
      <span className="flex items-center gap-5">
        <span className="hidden md:block">
          <Spark values={chronic ? [] : daily} width={110} height={30} />
        </span>
        <span className="w-[130px] text-right">
          <span className="num block text-[22px] font-light text-ink">{azn(e.excess_kwh * tariff)}</span>
          <span className="num block text-[12.5px] text-ink-3">{kwh(e.excess_kwh)}</span>
        </span>
      </span>
    </button>
  );
}

function PeerStrip({ e }: { e: Episode }) {
  const ref = e.reference_hour;
  const peers = e.peer_hours.map((p) => p.actual).sort((a, b) => a - b);
  if (!ref || !peers.length) return null;
  const median = peers[Math.floor(peers.length / 2)];
  const lo = Math.min(...peers, ref.actual) * 0.95;
  const hi = Math.max(...peers, ref.actual) * 1.03;
  const x = (v: number) => 4 + ((v - lo) / (hi - lo)) * 92;
  return (
    <div className="border border-line p-5">
      <p className="text-[15px] text-ink-2">
        Ən yüksək saat <span className="font-medium text-ink">{day(ref.timestamp, true)}, {ref.timestamp.slice(11, 16)}</span>:{" "}
        <span className="num text-mercan">{num(ref.actual, 1)}</span> kVt·s. Eyni saatda, oxşar hava və doluluqda {peers.length} normal saatın
        medianı <span className="num font-medium text-ink">{num(median, 1)}</span> kVt·s.
      </p>
      <div className="relative mt-4 h-8">
        <div className="absolute inset-x-0 top-1/2 h-px bg-line-strong" />
        {peers.map((v, i) => (
          <span key={i} className="absolute top-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-ink/40" style={{ left: `${x(v)}%` }} />
        ))}
        <span className="absolute top-1/2 h-5 w-px -translate-y-1/2 bg-ink" style={{ left: `${x(median)}%` }} />
        <span className="absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rotate-45 bg-mercan" style={{ left: `${x(ref.actual)}%` }} />
      </div>
      <div className="mt-2 flex justify-between text-[12.5px] text-ink-4">
        <span>normal saatlar ({e.comparison_method.toLowerCase()})</span>
        <span className="text-mercan">bu tapıntı</span>
      </div>
    </div>
  );
}

function CauseBars({ e }: { e: Episode }) {
  const causes = rankedCauses(e);
  const ranked = Boolean(e.causes?.length);
  return (
    <div className="space-y-2.5">
      {causes.map((c, i) => (
        <div key={c.code}>
          <div className="flex items-baseline justify-between gap-3 text-[15px]">
            <span className={i === 0 ? "font-medium text-ink" : "text-ink-2"}>{c.label_az || causeTitle(c.code)}</span>
            {ranked && <span className="num text-ink-3">{num(c.p * 100)} %</span>}
          </div>
          {ranked && (
            <div className="mt-2 h-[3px] bg-line">
              <div className="h-[3px]" style={{ width: `${Math.max(c.p * 100, 2)}%`, background: i === 0 ? "var(--mercan)" : "var(--mercan-line)" }} />
            </div>
          )}
        </div>
      ))}
      {!ranked && <p className="text-[12.5px] text-ink-3">Siqnal səviyyəsi: {e.confidence}</p>}
      {ranked && causes[0].code !== e.cause_class && (
        <p className="text-[13px] leading-relaxed text-ink-4">
          Model iki səbəb arasında tərəddüd edir (60 %-dən az əminlik); başlıqda qayda əsaslı səbəb saxlanılıb.
        </p>
      )}
      {ranked && <p className="text-[12.5px] text-ink-4">Səbəb modeli sintetik test dəstində yoxlanılıb (710 tapılmış hal): göstərilən səbəb 94 % düzgündür.</p>}
    </div>
  );
}

const REASONS = {
  approved: ["Səbəb yerində təsdiqləndi", "BMS jurnalı ilə uyğun gəlir", "Alt-sayğac göstərir"],
  needs_check: ["Yerində yoxlama lazımdır", "Alt-sayğac məlumatı lazımdır", "Əlavə kontekst lazımdır"],
  rejected: ["Planlı tədbir idi", "Sayğac xətası", "Qəbul edilən istismar rejimi"],
};

function DecisionPanel({ d, onSaved }: { d: EpisodeDetail; onSaved: () => void }) {
  const { me, analysisId } = useApp();
  const [status, setStatus] = useState<keyof typeof REASONS | null>(null);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const role = me?.role;
  const can = (s: keyof typeof REASONS) => role === "engineer" || (role === "operator" && s === "needs_check");

  const save = async () => {
    if (!status) return;
    setBusy(true);
    setErr(null);
    try {
      await post(`/api/analyses/${analysisId}/episodes/${d.ep_id}/decision`, {
        status,
        reason: reason || REASONS[status][0],
        note,
        version: d.decision?.version ?? 0,
      });
      setStatus(null);
      setNote("");
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section>
      <h3 className="eyebrow mb-4 text-ink-3">Mühəndis qərarı</h3>
      {d.decision ? (
        <p className="mb-3 text-[13.5px] text-ink-2">
          <StatusText status={statusOf(d)} /> · {d.decision.reason}
          {d.decision.note ? ` · ${d.decision.note}` : ""} <span className="text-ink-4">(v{d.decision.version})</span>
        </p>
      ) : (
        <p className="mb-3 text-[13.5px] text-ink-3">Hələ qərar verilməyib.</p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant={status === "approved" ? "primary" : "secondary"} disabled={!can("approved")} onClick={() => setStatus("approved")}>
          Təsdiqlə
        </Button>
        <Button size="sm" variant={status === "needs_check" ? "primary" : "secondary"} disabled={!can("needs_check")} onClick={() => setStatus("needs_check")}>
          Yoxlama istə
        </Button>
        <Button size="sm" variant={status === "rejected" ? "primary" : "danger"} disabled={!can("rejected")} onClick={() => setStatus("rejected")}>
          Rədd et
        </Button>
      </div>
      {role !== "engineer" && role !== "operator" && <p className="mt-2 text-[12.5px] text-ink-4">Bu rol yalnız baxa bilər.</p>}
      {status && (
        <div className="mt-4 space-y-3 border border-line p-4">
          <select className="select w-full" value={reason} onChange={(e) => setReason(e.target.value)}>
            {REASONS[status].map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
          <textarea className="field" rows={2} placeholder="Qeyd (istəyə bağlı)" value={note} onChange={(e) => setNote(e.target.value)} />
          {err && <Notice tone="error">{err}</Notice>}
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setStatus(null)}>
              Ləğv et
            </Button>
            <Button size="sm" variant="primary" onClick={save} disabled={busy}>
              {busy ? "Yazılır…" : "Qərarı yaz"}
            </Button>
          </div>
        </div>
      )}
      {d.decision_history.length > 1 && (
        <details className="mt-3 text-[13px] text-ink-3">
          <summary className="cursor-pointer py-3">Qərar tarixçəsi ({d.decision_history.length})</summary>
          <ul className="mt-2 space-y-1">
            {d.decision_history.map((h) => (
              <li key={h.version}>
                v{h.version} · {h.status} · {h.reason} · {h.user_id} · {h.timestamp.slice(0, 16).replace("T", " ")}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function FindingDrawer({
  e,
  rank,
  ew,
  onClose,
}: {
  e: Episode | null;
  rank: number;
  ew?: EW;
  onClose: () => void;
}) {
  const { summary, analysisId, reloadEpisodes, reloadAll } = useApp();
  const [detail, setDetail] = useState<EpisodeDetail | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!e || !analysisId) return setDetail(null);
    let alive = true;
    get<EpisodeDetail>(`/api/analyses/${analysisId}/episodes/${e.ep_id}`).then((d) => alive && setDetail(d));
    return () => {
      alive = false;
    };
  }, [e, analysisId, tick]);

  useEffect(() => {
    const esc = (k: KeyboardEvent) => k.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);

  // While open: the page behind does not scroll, focus starts in the sheet and returns to where it was.
  const open = Boolean(e && summary);
  const sheet = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!open) return;
    const back = document.activeElement as HTMLElement | null;
    document.documentElement.classList.add("scroll-lock");
    sheet.current?.focus({ preventScroll: true });
    return () => {
      document.documentElement.classList.remove("scroll-lock");
      back?.focus?.({ preventScroll: true });
    };
  }, [open]);

  const hours = useMemo(() => {
    if (!e || !summary) return [];
    if (isChronic(e)) {
      // a representative 4 weeks for a whole-year pattern
      return hoursBetween(summary.series, shiftDate(e.end_date, -27), e.end_date);
    }
    const len = daysBetween(e.start_date, e.end_date);
    const padDays = Math.min(4, Math.max(2, Math.round(len / 4)));
    const h = hoursBetween(summary.series, shiftDate(e.start_date, -padDays), shiftDate(e.end_date, padDays));
    return h.length > 24 * 60 ? h.filter((_, i) => i % 3 === 0) : h;
  }, [e, summary]);

  if (!e || !summary) return null;
  const tariff = summary.building.tariff;
  const chronic = isChronic(e);
  const saved = async () => {
    setTick((t) => t + 1);
    await reloadEpisodes();
    await reloadAll();
  };
  const plain = detail?.plain ?? e.plain;
  const steps = plain?.steps ?? (detail?.explanation?.steps_az ?? e.action.split(";")).map((s) => s.trim()).filter(Boolean);

  // Rendered into <body>: above the sticky header, outside the page's fade layer.
  return createPortal(
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-label={`Tapıntı ${rank}: ${causeTitle(e.cause_class)}`}>
      <div className="motion-fade absolute inset-0 bg-[var(--scrim)]" onClick={onClose} />
      <aside
        ref={sheet}
        tabIndex={-1}
        className="motion-slide-in relative flex h-full w-[min(780px,100vw)] flex-col bg-panel shadow-[var(--shadow-pop)] outline-none sm:border-l sm:border-line-strong"
      >
        <header className="pt-safe border-b border-line">
          <div className="flex items-start gap-3 py-4 pl-5 pr-2 sm:gap-5 sm:py-6 sm:pl-8 sm:pr-6">
          <span className="numeral mt-1 text-[32px] text-mercan sm:text-[40px]">{rank}</span>
          <div className="min-w-0 flex-1">
            <h2 className="text-[21px] font-light leading-snug sm:text-[25px]">{plain?.what ?? causeTitle(e.cause_class)}.</h2>
            <p className="mt-2 text-[14.5px] text-ink-3">{plain?.fact ?? `${period(e.start_date, e.end_date)} · ${e.part_of_day}`}.</p>
            {plain?.also && <p className="mt-1 text-[14.5px] text-ink-3">Digər ehtimal: {plain.also}.</p>}
          </div>
          <CloseButton onClick={onClose} />
          </div>
        </header>

        <div className="flex-1 space-y-10 overflow-y-auto overscroll-contain px-5 pb-[calc(2rem+env(safe-area-inset-bottom))] pt-6 sm:px-8 sm:py-8">
          <section>
            <h3 className="text-[19px] text-ink">Nə etməli</h3>
            <ol className="mt-4 space-y-3 text-[16px] leading-relaxed text-ink-2">
              {steps.map((s, i) => (
                <li key={i} className="flex gap-3">
                  <span className="num w-5 shrink-0 text-ink-4">{i + 1}</span>
                  <span>{s}</span>
                </li>
              ))}
            </ol>
            <p className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-1 text-[14.5px] text-ink-3">
              {plain && <span>İcraçı: {plain.who}</span>}
              <button
                className="hit text-left text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan"
                onClick={() => download(`/api/analyses/${analysisId}/episodes/${e.ep_id}/work-order.pdf`, `Energy360-is-tapsirigi-${e.ep_id}.pdf`)}
              >
                İş tapşırığını çap et (PDF)
              </button>
            </p>
          </section>

          <section>
            <h3 className="text-[19px] text-ink">Nə qədər itib</h3>
            <p className="mt-3 text-[16px] leading-relaxed text-ink-2">
              Bu dövrdə <span className="num text-mercan">{num(e.excess_kwh * tariff)} AZN</span> ({num(e.excess_kwh)} kVt·saat), {num(daysBetween(e.start_date, e.end_date))} gün ərzində.
              {ew && !chronic && ew.lead_days != null && (
                <>
                  {" "}
                  Vaxtında xəbər tutulsaydı, bunun təxminən {approx(ew.avoidable_azn)} AZN-nin qarşısı alınardı.
                </>
              )}
            </p>
            <p className="mt-2 text-[16px] leading-relaxed text-ink-2">
              {exposureKwh(e) > 0 ? (
                <>
                  Heç nə düzəldilməsə, gələn il təxminən <span className="num text-mercan">{approx(exposureKwh(e) * tariff)} AZN</span> yenə itəcək
                  {recurrence(e) === "medium" ? " (mövsümi problemdir, təkrarlanma ehtimalı orta)" : ""}.
                </>
              ) : (
                <>Birdəfəlik hadisəyə oxşayır: gələn il təkrarlanması gözlənilmir.</>
              )}
            </p>
          </section>

          <section>
            <h3 className="text-[19px] text-ink">Sübut</h3>
            <p className="mt-3 text-[16px] leading-relaxed text-ink">{plain?.chart_title ?? "Faktiki və gözlənilən sərf"}.</p>
            <div className="mb-2 mt-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
              <p className="text-[13px] text-ink-3">{chronic ? "Son 4 həftə, saatlıq" : "Dövr, saatlıq"}</p>
              <Legend
                items={[
                  { label: "Faktiki", color: CHART.actual },
                  { label: "Gözlənilən", color: CHART.expected, dash: true },
                  { label: "Artıq", color: "rgba(217,45,32,0.35)", fill: true },
                ]}
              />
            </div>
            <DetailChart hours={hours} episode={chronic ? { ...e, start_date: hours[0]?.timestamp.slice(0, 10) ?? e.start_date } : e} />
            {plain && plain.proof.length > 0 && (
              <div className="mt-5 space-y-2 text-[15px] leading-relaxed text-ink-2">
                {plain.proof.slice(0, 2).map((t, i) => (
                  <p key={i}>{t}</p>
                ))}
              </div>
            )}
            {e.crosscheck && (
              <p className="mt-3 text-[15px] leading-relaxed text-ink-2">
                <span className="text-ink">İkinci yoxlama, modelsiz:</span> eyni saatda, oxşar hava və insan sayında olan normal saatlarla müqayisə
                təxminən <span className="num">{approx(e.crosscheck.kwh)} kVt·saat</span> artıq sərf verir (model: {approx(e.crosscheck.model_kwh)}).{" "}
                {e.crosscheck.agree
                  ? "İki üsul uyğun gəlir."
                  : e.crosscheck.reason === "coverage"
                    ? "Oxşar saat azdır: həcmi yerində yoxlayın."
                    : "İki üsul fərqli nəticə verir: həcmi yerində yoxlayın."}
              </p>
            )}
          </section>

          <details className="group border-y border-line">
            <summary className="flex min-h-12 cursor-pointer items-center justify-between py-3 text-[16px] text-ink">
              Ətraflı: səbəblərin ehtimalı, müqayisə saatları, erkən siqnal
              <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.3" className="shrink-0 transition-transform group-open:rotate-180" aria-hidden>
                <path d="M2.5 5l4.5 4.5L11.5 5" />
              </svg>
            </summary>
            <div className="space-y-8 pb-6 pt-3">
              <div>
                <h4 className="mb-3 text-[13px] font-medium text-ink-3">Səbəblərin ehtimalı</h4>
                <CauseBars e={e} />
                <p className="mt-4 text-[14.5px] leading-relaxed text-ink-2">{e.cause}</p>
                {plain?.confidence && <p className="mt-2 text-[14.5px] text-ink-3">Etibarlılıq: {plain.confidence} (siqnalın gücü {num(e.signal_z)}).</p>}
                <p className="mt-1 text-[14.5px] text-ink-3">Avadanlıq: {e.equipment_hint}</p>
              </div>
              <div>
                <h4 className="mb-3 text-[13px] font-medium text-ink-3">Ən yüksək saat və oxşar normal saatlar</h4>
                <PeerStrip e={e} />
                {plain?.proof.slice(2).map((t, i) => (
                  <p key={i} className="mt-3 text-[14.5px] text-ink-2">
                    {t}
                  </p>
                ))}
                <details className="mt-2 text-[14px] text-ink-3">
              <summary className="cursor-pointer py-3">Müqayisə olunan {e.peer_count} normal saat</summary>
              <div className="mt-3 max-h-56 overflow-y-auto border border-line">
                <table className="w-full text-left text-[12.5px]">
                  <thead className="sticky top-0 bg-panel text-ink-4">
                    <tr>
                      <th className="px-3 py-1.5 font-medium">Saat</th>
                      <th className="px-3 py-1.5 text-right font-medium">Faktiki</th>
                      <th className="px-3 py-1.5 text-right font-medium">°C</th>
                      <th className="px-3 py-1.5 text-right font-medium">Nəfər</th>
                    </tr>
                  </thead>
                  <tbody className="num">
                    {e.peer_hours.map((p) => (
                      <tr key={p.timestamp} className="border-t border-line">
                        <td className="px-3 py-1.5">
                          {day(p.timestamp, true)} {p.timestamp.slice(11, 16)}
                        </td>
                        <td className="px-3 py-1.5 text-right">{num(p.actual, 1)}</td>
                        <td className="px-3 py-1.5 text-right">{num(p.temperature, 1)}</td>
                        <td className="px-3 py-1.5 text-right">{num(p.occupancy)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
                </details>
              </div>
              <div className="space-y-3">
                <h4 className="text-[13px] font-medium text-ink-3">Erkən siqnal</h4>
          {ew && !chronic && ew.lead_days != null && (
            <Notice tone="info">
              Energy360 bunu canlı rejimdə {day(ew.alarm_at ?? e.start_date)} tarixində ({alarmDay(ew.lead_days)}) siqnal edərdi. Siqnaldan sonra
              reaksiya verilsəydi təxminən <b className="num">{kwh(ew.avoidable_kwh)}</b> (<b className="num">{azn(ew.avoidable_azn)}</b>) qənaət olunardı.
            </Notice>
          )}
          {ew && !chronic && ew.lead_days == null && (
            <Notice tone="info">
              Bu tapıntı ilin bütün məlumatı ilə tapılıb. Canlı rejimdə (model yalnız keçmişi görəndə) {ewReason(ew.status)}.
            </Notice>
          )}
              </div>
            </div>
          </details>

          {detail ? (
            <>
              <DecisionPanel d={detail} onSaved={saved} />
              <InterventionSection detail={detail} onSaved={saved} />
            </>
          ) : (
            <p className="text-[13px] text-ink-4">Qərar məlumatı yüklənir…</p>
          )}
        </div>
      </aside>
    </div>,
    document.body,
  );
}
