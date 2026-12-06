import type { Finding, RunResult, Scenario } from "../types";
import { cn } from "../lib/cn";
import { CLASS_LABEL, dayMonth, days, n0, n1, period } from "../lib/format";
import { SeriesChart } from "./charts";
import { Confidence, Field, Meter, buttonClass } from "./ui";

/** The official table, set as a spec sheet. Click a row to open its evidence. */
export function FindingsSheet({ r, selected, onSelect, scenario }: { r: RunResult; selected: string | null; onSelect: (id: string) => void; scenario: Scenario }) {
  const max = Math.max(...r.findings.map((f) => f.kwh), 1);
  const rows = r.findings.slice(0, 25);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[13.5px]">
        <thead>
          <tr className="label text-left">
            <th className="w-10 border-b border-line py-2.5 pr-3 font-medium">№</th>
            <th className="border-b border-line py-2.5 pr-6 font-medium">Dövr</th>
            <th className="border-b border-line py-2.5 pr-6 font-medium">Günün hissəsi</th>
            <th className="border-b border-line py-2.5 pr-6 font-medium">Nə baş verib</th>
            <th className="w-[22%] border-b border-line py-2.5 pr-6 text-right font-medium">Artıq, kVt·saat</th>
            <th className="border-b border-line py-2.5 pr-6 text-right font-medium">Qarşısı alınan</th>
            <th className="border-b border-line py-2.5 font-medium">Etibar</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((f) => {
            const on = f.id === selected;
            return (
              <tr
                key={f.id}
                onClick={() => onSelect(f.id)}
                aria-selected={on}
                className={cn("cursor-pointer transition-colors duration-100", on ? "bg-panel" : "hover:bg-panel/60")}
              >
                <td className={cn("num border-b border-line py-3 pr-3 align-top text-[12px]", on ? "text-waste" : "text-faint")}>{f.id}</td>
                <td className="num border-b border-line py-3 pr-6 align-top text-[12.5px] whitespace-nowrap">
                  {period(f.start, f.end)}
                  <div className="text-[11px] text-faint">{f.kind === "spike" ? `${f.hours} saat` : `${days(f.start, f.end)} gün`}</div>
                </td>
                <td className="border-b border-line py-3 pr-6 align-top whitespace-nowrap text-dim">{f.part}</td>
                <td className="border-b border-line py-3 pr-6 align-top">{CLASS_LABEL[f.cls] ?? f.cls}</td>
                <td className="border-b border-line py-3 pr-6 align-top">
                  <div className="num text-right">{n0(f.kwh)}</div>
                  <div className="mt-2">
                    <Meter value={f.kwh} max={max} />
                  </div>
                </td>
                <td className="num border-b border-line py-3 pr-6 text-right align-top text-dim">{f.saved_kwh[scenario] > 0 ? n0(f.saved_kwh[scenario]) : "–"}</td>
                <td className="border-b border-line py-3 align-top text-[12.5px] whitespace-nowrap">
                  <Confidence level={f.confidence} />
                </td>
              </tr>
            );
          })}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={4} className="label pt-3">Cəmi, {rows.length} tapıntı</td>
            <td className="num pt-3 pr-6 text-right">{n0(r.summary.waste_kwh)}</td>
            <td className="num pt-3 pr-6 text-right text-dim">{n0(r.summary.saved_kwh[scenario])}</td>
            <td />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

export function ExportLinks({ r }: { r: RunResult }) {
  return (
    <>
      <a className={buttonClass("secondary")} href={r.files.xlsx}>Excel</a>
      <a className={buttonClass("ghost")} href={r.files.csv}>CSV</a>
    </>
  );
}

/** One finding, argued: the case on the left, the two pictures on the right. */
export function Evidence({ f, scenario }: { f: Finding; scenario: Scenario }) {
  const d = f.detail as Record<string, number | string | undefined>;
  const daily = f.series.map((p) => ({ key: p.date, actual: p.actual, expected: p.expected, flag: p.flag }));
  const hourly = f.profile.map((p) => ({ key: p.h, actual: p.actual, expected: p.expected, flag: p.flag }));
  return (
    <div className="grid gap-x-14 gap-y-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <div>
        <div className="label">{f.id}, {f.part}</div>
        <h3 className="display mt-3 mb-1 text-[34px]">{CLASS_LABEL[f.cls] ?? f.cls}</h3>
        <div className="num mb-6 text-[13px] text-dim">{period(f.start, f.end)}</div>

        <div className="mb-8 flex items-baseline gap-3">
          <span className="num text-[44px] leading-none font-light tracking-tight text-waste">{n0(f.kwh)}</span>
          <span className="text-dim">kVt·saat artıq, {f.hours} saat ərzində</span>
        </div>

        <dl className="m-0 mb-8">
          <Field name="Orta faktiki">{n0(Number(d.actual_mean ?? 0))} kVt·saat/saat</Field>
          <Field name="Gözlənilən (kölgə bina)">{n0(Number(d.expected_mean ?? 0))} kVt·saat/saat</Field>
          {d.mean_temp !== undefined && <Field name="Orta xarici temperatur">{n1(Number(d.mean_temp))} °C</Field>}
          <Field name="Siqnal gücü">z = {n1(f.z)}</Field>
          <Field name="Sentinel xəbər verərdi">{f.alarm_date ? dayMonth(f.alarm_date) : "–"}</Field>
          <Field name="Qarşısı alınan (replay)">{n0(f.saved_kwh[scenario])} kVt·saat</Field>
          <Field name="Etibar" mono={false}>
            <Confidence level={f.confidence} />
          </Field>
        </dl>

        <Para name="Niyə israf sayırıq">{f.evidence}</Para>
        <Para name="Ehtimal olunan səbəb">{f.cause}</Para>
        <Para name="Avadanlıq">{f.equipment}</Para>
        <Para name="İş sifarişi">{f.action}</Para>
      </div>

      <div className="flex flex-col gap-10">
        <SeriesChart
          data={daily}
          title={f.kind === "nonwork_uplift" ? "Qeyri-iş günləri, gündəlik cəm" : `${f.part}, gündəlik cəm, tapıntı ±10 gün`}
          tick={(k) => dayMonth(String(k))}
          height={240}
        />
        <SeriesChart
          data={hourly}
          title={`Ən pis gün, ${dayMonth(f.peak_day)}: saatlıq`}
          tick={(k) => `${String(k).padStart(2, "0")}`}
          ticks={[0, 3, 6, 9, 12, 15, 18, 21]}
          height={200}
          unit="kVt·saat/saat"
        />
      </div>
    </div>
  );
}

function Para({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div className="mb-5">
      <div className="label mb-1.5">{name}</div>
      <p className="m-0 max-w-[60ch] leading-relaxed">{children}</p>
    </div>
  );
}

const SC: { k: Scenario; name: string }[] = [
  { k: "low", name: "Aşağı" },
  { k: "base", name: "Əsas" },
  { k: "high", name: "Yuxarı" },
];

/** The replay, as a small table with its assumptions written out. */
export function Replay({ r, scenario, setScenario }: { r: RunResult; scenario: Scenario; setScenario: (s: Scenario) => void }) {
  const s = r.summary;
  const row = (name: string, f: (k: Scenario) => string) => (
    <tr>
      <td className="border-b border-line py-2.5 pr-6 text-dim">{name}</td>
      {SC.map(({ k }) => (
        <td key={k} className={cn("num border-b border-line py-2.5 pr-2 text-right", k === scenario ? "text-text" : "text-faint")}>
          {f(k)}
        </td>
      ))}
    </tr>
  );
  return (
    <div className="grid gap-x-14 gap-y-8 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
      <div>
        <p className="m-0 mb-6 max-w-[62ch] leading-relaxed text-dim">
          İl saat-saat yenidən oynadılır. Hər tapıntı üçün Sentinel-in ilk xəbərdarlıq günü yalnız həmin günə qədər
          məlum olan data ilə tapılır. Xəbərdarlıqdan və düzəliş gecikməsindən sonra gələn israf, səbəbin aradan
          qaldırıla bilən payına vurulur.
        </p>
        <table className="w-full border-collapse text-[13.5px]">
          <thead>
            <tr>
              <th className="border-b border-line py-2.5 text-left" />
              {SC.map(({ k, name }) => (
                <th key={k} className="border-b border-line py-2 pr-2 text-right">
                  <button
                    type="button"
                    onClick={() => setScenario(k)}
                    className={cn("label cursor-pointer border-b pb-0.5 transition-colors", k === scenario ? "border-text text-text" : "border-transparent hover:text-dim")}
                  >
                    {name}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {row("Qarşısı alınan, kVt·saat/il", (k) => n0(s.saved_kwh[k]))}
            {row("İllik sərfin payı", (k) => `${n1(s.saved_pct[k])} %`)}
            {row("Pulla, AZN/il", (k) => n0(s.saved_azn[k]))}
            {row("Xəbərdarlıqdan düzəlişə", (k) => `${s.assumptions.lag_days[k]} gün`)}
          </tbody>
        </table>
      </div>
      <dl className="m-0 self-start">
        <Field name="Aşkarlanan israf">{n0(s.waste_kwh)} kVt·saat</Field>
        <Field name="Onun dəyəri">{n0(s.waste_azn)} AZN</Field>
        <Field name="Tarif">{String(s.tariff_azn_per_kwh).replace(".", ",")} AZN/kVt·saat</Field>
        <Field name="Xəbərdarlıq qaydası" mono={false}>
          <span className="text-[13px]">kumulyativ z ≥ 3, aşağı ssenaridə 4</span>
        </Field>
        <Field name="Düzəliş payı" mono={false}>
          <span className="text-[13px]">qrafik 0,9; çiller 0,85; qızdırıcı 0,5</span>
        </Field>
      </dl>
    </div>
  );
}
