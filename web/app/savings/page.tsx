"use client";

import { useEffect, useState } from "react";
import { CountUp } from "@/components/Motion";
import { post } from "@/lib/api";
import { approx, azn, kwh, num, pct } from "@/lib/format";
import { exposureKwh } from "@/lib/recurrence";
import { useApp } from "@/lib/store";
import type { SimResult } from "@/lib/types";
import { Button, Card, Empty, Label, Notice, PageHeader, Segmented, cx } from "@/components/ui";
import { SavingsLedger } from "@/components/Ledger";

type Mode = "portfolio" | "esco";
interface Opts {
  delay_hours: number;
  capture_rate: number;
  chronic_share: number;
  rebound: number;
  commercial_mode: Mode;
  building_count: number;
  annual_license_azn: number;
  integration_cost_per_building_azn: number;
  esco_share: number;
}

const PRESETS: Record<string, { label: string; hint: string; o: Partial<Opts> }> = {
  cautious: { label: "Ehtiyatlı", hint: "Gec reaksiya, az tutulma", o: { delay_hours: 24, capture_rate: 0.3, chronic_share: 0.3, rebound: 0.15 } },
  base: { label: "Əsas", hint: "3 saatda reaksiya, yarısı tutulur", o: { delay_hours: 3, capture_rate: 0.5, chronic_share: 0.5, rebound: 0.1 } },
  strong: { label: "Güclü", hint: "BMS ilə 1 saatda reaksiya", o: { delay_hours: 1, capture_rate: 0.75, chronic_share: 0.7, rebound: 0.05 } },
};

const DEFAULTS: Opts = {
  delay_hours: 3,
  capture_rate: 0.5,
  chronic_share: 0.5,
  rebound: 0.1,
  commercial_mode: "portfolio",
  building_count: 20,
  annual_license_azn: 15000,
  integration_cost_per_building_azn: 500,
  esco_share: 0.25,
};

function Slider({ label, value, min, max, step, onChange, fmt }: { label: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void; fmt: (v: number) => string }) {
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between text-[13.5px]">
        <span className="text-ink-2">{label}</span>
        <span className="num font-medium">{fmt(value)}</span>
      </div>
      <input type="range" className="h-8 w-full" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
    </div>
  );
}

export default function SavingsPage() {
  const { analysisId, summary, episodes } = useApp();
  const [o, setO] = useState<Opts>(DEFAULTS);
  const [preset, setPreset] = useState("base");
  const [r, setR] = useState<SimResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [adv, setAdv] = useState(false);

  useEffect(() => {
    if (!analysisId) return;
    const t = setTimeout(() => {
      post<SimResult>(`/api/analyses/${analysisId}/simulate`, o)
        .then((x) => {
          setR(x);
          setErr(null);
        })
        .catch((e) => setErr(e.message));
    }, 150);
    return () => clearTimeout(t);
  }, [analysisId, o]);

  if (!summary) return <Empty title="Əvvəlcə fayl yükləyin" body="Qənaət hesabı tapılmış artıq sərfiyyata əsaslanır." />;
  const set = (p: Partial<Opts>) => setO((x) => ({ ...x, ...p }));
  const tariff = summary.building.tariff;
  const nextYear = episodes.filter((e) => e.decision?.status !== "rejected").reduce((s, e) => s + exposureKwh(e), 0);
  const payback = r && r.recurring_net_azn > 0 ? (r.integration_azn / r.recurring_net_azn) * 12 : null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Qənaəti sübut edin."
        sub={
          nextYear > 0
            ? `Heç nə düzəldilməsə, gələn il bu binada təxminən ${approx(nextYear * tariff)} AZN-lik itki təkrarlanacaq. Aşağıda: nə təsdiqlənib, nə düzəldilib, nə sayğacla ölçülüb.`
            : "Hansı tapıntı təsdiqlənib, düzəldilib və sayğacla ölçülüb; düzəldilməsə gələn il nə qədər itki gözlənilir."
        }
      />

      <SavingsLedger />

      <div className="pt-2">
        <h2 className="text-[24px] font-light sm:text-[26px]">Portfel və biznes modeli</h2>
        <p className="mt-1 text-[13.5px] text-ink-3">Bu binada tapılanlar 20 oxşar binaya tətbiq olunsa: ssenari, ölçülmüş qənaət deyil</p>
      </div>

      {err && <Notice tone="error">{err === "equipment_required" ? "Simulyator üçün avadanlıq faylı lazımdır." : err}</Notice>}

      <Card className="p-5 sm:p-7">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <Segmented
            value={o.commercial_mode}
            onChange={(v) => set({ commercial_mode: v })}
            options={[
              { value: "portfolio", label: "Dövlət portfeli (sabit lisenziya)" },
              { value: "esco", label: "ESCO (qənaətdən pay)" },
            ]}
          />
          <div className="flex flex-wrap gap-2">
            {Object.entries(PRESETS).map(([k, p]) => (
              <Button
                key={k}
                size="sm"
                variant={preset === k ? "primary" : "secondary"}
                title={p.hint}
                onClick={() => {
                  setPreset(k);
                  set(p.o);
                }}
              >
                {p.label}
              </Button>
            ))}
          </div>
        </div>

        {r && (
          <div className="mt-7 grid gap-8 md:grid-cols-[1.3fr_1fr]">
            <div>
              <p className="text-[13px] font-medium text-ink-3">Sifarişçinin illik xalis faydası (2-ci ildən)</p>
              <p className="numeral mt-3 text-[44px] text-ok sm:text-[64px]"><CountUp value={r.recurring_net_azn} suffix=" AZN" /></p>
              <p className="mt-3 text-[14.5px] text-ink-2">
                {num(o.building_count)} bina üzrə ildə <span className="num font-medium text-ink">{kwh(r.annual_kwh_per_building * o.building_count)}</span>{" "}
                qənaət ({azn(r.gross_azn)}). Birinci il inteqrasiya xərci ilə xalis fayda <span className="num font-medium text-ink">{azn(r.first_year_net_azn)}</span>
                {payback != null && (
                  <>
                    , inteqrasiya xərci <span className="num font-medium text-ink">{num(payback, 1)} ayda</span> qayıdır
                  </>
                )}
                .
              </p>
            </div>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-4 text-[13.5px]">
              <div>
                <dt className="text-ink-3">1 bina, illik qənaət</dt>
                <dd className="numeral mt-2 text-[22px] sm:text-[26px]">{kwh(r.annual_kwh_per_building)}</dd>
              </div>
              <div>
                <dt className="text-ink-3">1 bina, pulla</dt>
                <dd className="numeral mt-2 text-[22px] sm:text-[26px]">{azn(r.annual_kwh_per_building * tariff)}</dd>
              </div>
              <div>
                <dt className="text-ink-3">{o.commercial_mode === "esco" ? "Energy360 payı" : "Energy360 lisenziyası"}</dt>
                <dd className="numeral mt-2 text-[22px] sm:text-[26px]">{azn(r.fee_azn)} / il</dd>
              </div>
              <div>
                <dt className="text-ink-3">Birdəfəlik inteqrasiya</dt>
                <dd className="numeral mt-2 text-[22px] sm:text-[26px]">{azn(r.integration_azn)}</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-ink-3">Qənaətin bölgüsü</dt>
                <dd className="mt-1.5">
                  <div className="flex h-2.5 overflow-hidden rounded-full bg-sunken">
                    <div className="bg-ok" style={{ width: `${(r.recurring_net_azn / Math.max(r.gross_azn, 1)) * 100}%` }} />
                    <div className="bg-accent/60" style={{ width: `${(r.fee_azn / Math.max(r.gross_azn, 1)) * 100}%` }} />
                  </div>
                  <p className="mt-1.5 flex justify-between text-[12.5px] text-ink-3">
                    <span>sifarişçi {pct(r.recurring_net_azn / Math.max(r.gross_azn, 1), 0)}</span>
                    <span>Energy360 {pct(r.fee_azn / Math.max(r.gross_azn, 1), 0)}</span>
                  </p>
                </dd>
              </div>
              <p className="col-span-2 text-[12.5px] text-ink-3">
                Tarif {num(tariff, 3)} AZN/kVt·saat
                {Math.abs(tariff - 0.125) < 1e-9 && ": Tarif Şurasının 29.12.2024 tarixli 19 nömrəli qərarı, qeyri-əhali «digər» qrupu, ƏDV ilə"}.
              </p>
            </dl>
            {r.breakdown_kwh && summary && (
              <div className="mt-6 border-t border-line pt-5 text-[14px]">
                <p className="mb-3 text-[15px] text-ink">Bu rəqəm haradan gəlir (1 bina, il)</p>
                <ul className="divide-y divide-line">
                  {[
                    { k: "Tapılan artıq sərf", v: summary.excess_kwh, muted: true },
                    { k: "Vaxtında xəbər: tapıntıların qarşısı alınan hissəsi", v: r.breakdown_kwh.episodes },
                    { k: "Qeyri-iş saatlarında işıqlandırma", v: r.breakdown_kwh.lighting },
                    { k: "Axşam ventilyasiyası", v: r.breakdown_kwh.ventilation },
                    { k: "Qeyri-iş günü rejimi", v: r.breakdown_kwh.recurring },
                    { k: "Geri artım (düzəlişdən sonra bir hissə qayıdır)", v: r.breakdown_kwh.rebound },
                  ]
                    .filter((x) => x.muted || Math.abs(x.v) >= 1)
                    .map((x) => (
                      <li key={x.k} className="flex items-baseline justify-between gap-4 py-2">
                        <span className={x.muted ? "text-ink-3" : "text-ink-2"}>{x.k}</span>
                        <span className={cx("num whitespace-nowrap", x.muted ? "text-ink-3" : x.v < 0 ? "text-waste" : "text-ink")}>
                          {x.muted ? "" : x.v < 0 ? "− " : "+ "}
                          {kwh(Math.abs(x.v))}
                        </span>
                      </li>
                    ))}
                  <li className="flex items-baseline justify-between gap-4 py-2 font-medium">
                    <span className="text-ink">Qənaət</span>
                    <span className="num whitespace-nowrap text-ok">
                      {kwh(r.annual_kwh_per_building)} · {azn(r.annual_kwh_per_building * tariff)}
                    </span>
                  </li>
                </ul>
              </div>
            )}
          </div>
        )}
      </Card>

      <Card className="p-5 sm:p-7">
        <button className="flex min-h-11 w-full items-center justify-between gap-4 text-left" onClick={() => setAdv((v) => !v)} aria-expanded={adv}>
          <span>
            <span className="block text-[19px] font-light">Fərziyyələr</span>
            <span className="block text-[13px] text-ink-3">Reaksiya, tutulma, portfel və müqavilə şərtləri</span>
          </span>
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.8" className={`text-ink-3 transition-transform ${adv ? "rotate-180" : ""}`}>
            <path d="M4.5 7l4.5 4.5L13.5 7" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
        {adv && (
          <div className="mt-6 grid gap-x-10 gap-y-5 md:grid-cols-2">
            <Slider label="Reaksiya gecikməsi" value={o.delay_hours} min={0} max={72} step={1} onChange={(v) => set({ delay_hours: v })} fmt={(v) => `${v} saat`} />
            <Slider label="Epizodik itkilərin tutulma payı" value={o.capture_rate} min={0} max={1} step={0.05} onChange={(v) => set({ capture_rate: v })} fmt={(v) => pct(v, 0)} />
            <Slider label="Qeyri-iş günü artığının azaldılması" value={o.chronic_share} min={0} max={1} step={0.05} onChange={(v) => set({ chronic_share: v })} fmt={(v) => pct(v, 0)} />
            <Slider label="Geri artım (rebound) ehtiyatı" value={o.rebound} min={0} max={0.5} step={0.01} onChange={(v) => set({ rebound: v })} fmt={(v) => pct(v, 0)} />
            <div>
              <Label>Bina sayı</Label>
              <input type="number" className="field" min={1} value={o.building_count} onChange={(e) => set({ building_count: Math.max(1, Number(e.target.value)) })} />
            </div>
            {o.commercial_mode === "esco" ? (
              <Slider label="Energy360 payı (qənaətdən)" value={o.esco_share} min={0} max={0.6} step={0.01} onChange={(v) => set({ esco_share: v })} fmt={(v) => pct(v, 0)} />
            ) : (
              <div>
                <Label>İllik mərkəzi lisenziya, AZN</Label>
                <input type="number" className="field" min={0} value={o.annual_license_azn} onChange={(e) => set({ annual_license_azn: Number(e.target.value) })} />
              </div>
            )}
            <div>
              <Label>Birdəfəlik inteqrasiya, AZN / bina</Label>
              <input type="number" className="field" min={0} value={o.integration_cost_per_building_azn} onChange={(e) => set({ integration_cost_per_building_azn: Number(e.target.value) })} />
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
