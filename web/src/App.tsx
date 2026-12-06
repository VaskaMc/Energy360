import { useEffect, useRef, useState } from "react";
import { analyzeFile, analyzeSample, health } from "./api";
import { Ask } from "./components/Ask";
import { Heatmap, YearStrip } from "./components/charts";
import { Evidence, ExportLinks, FindingsSheet, Replay } from "./components/sections";
import { Section, buttonClass } from "./components/ui";
import { cn } from "./lib/cn";
import { n0, n1 } from "./lib/format";
import type { RunResult, Scenario } from "./types";

type Theme = "dark" | "light";

/** One file input for the whole page; every "upload" control is a <label> for it, so the browser opens its own picker. */
const FILE_INPUT = "sentinel-file";

function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem("theme") as Theme) || "light");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "dark" ? "light" : "dark"))];
}

export default function App() {
  const [run, setRun] = useState<RunResult | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [scenario, setScenario] = useState<Scenario>("base");
  const [tariff, setTariff] = useState(0.125);
  const [llm, setLlm] = useState(false);
  const [drag, setDrag] = useState(false);
  const [theme, toggleTheme] = useTheme();
  const evidenceRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    health()
      .then((h) => setLlm(h.llm))
      .catch(() => setLlm(false));
  }, []);

  useEffect(() => {
    if (!busy) return;
    const t0 = performance.now();
    const id = setInterval(() => setElapsed((performance.now() - t0) / 1000), 100);
    return () => clearInterval(id);
  }, [busy]);

  async function go(name: string, p: () => Promise<RunResult>) {
    setBusy(name);
    setElapsed(0);
    setErr(null);
    try {
      const r = await p();
      setRun(r);
      setSel(r.findings[0]?.id ?? null);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const openFile = (f: File) => go(f.name, () => analyzeFile(f, tariff));
  const select = (id: string) => {
    setSel(id);
    evidenceRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const finding = run?.findings.find((f) => f.id === sel) ?? null;

  return (
    <div
      className="min-h-dvh"
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        const f = e.dataTransfer.files?.[0];
        if (f) openFile(f);
      }}
    >
      <header className="no-print sticky top-0 z-30 border-b border-line bg-bg/95 backdrop-blur">
        <div className="wrap flex h-16 items-center gap-6">
          <div className="flex items-baseline gap-3">
            <span className="text-[13px] font-semibold tracking-[0.32em]">SENTINEL</span>
            <span className="hidden text-[12px] text-faint sm:inline">Energy360</span>
          </div>
          <div className="num hidden min-w-0 flex-1 truncate text-[12px] text-faint md:block">
            {run && !busy && `${run.source}, ${n0(run.meta.hours)} saat, ${run.meta.start} – ${run.meta.end}`}
          </div>
          <div className="ml-auto flex items-center gap-2">
            <label className="hidden items-center gap-2 text-[12px] text-faint lg:flex">
              Tarif
              <input
                type="number"
                step="0.005"
                min="0"
                value={tariff}
                onChange={(e) => setTariff(Number(e.target.value))}
                className="num h-8 w-[72px] border border-line bg-transparent px-2 text-[12px] text-text outline-none focus:border-text"
              />
              AZN
            </label>
            <button type="button" onClick={toggleTheme} className={buttonClass("ghost", "px-3")} aria-label="Mövzu">
              {theme === "dark" ? "Gündüz" : "Gecə"}
            </button>
            <input
              id={FILE_INPUT}
              type="file"
              accept=".xlsx,.xls,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel,text/csv"
              className="sr-only"
              tabIndex={-1}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) openFile(f);
                e.target.value = "";
              }}
            />
            <label htmlFor={FILE_INPUT} aria-disabled={!!busy} className={buttonClass(run ? "primary" : "secondary", cn("cursor-pointer", busy && "pointer-events-none opacity-40"))}>
              Fayl yüklə
            </label>
          </div>
        </div>
        <div className="relative h-px overflow-hidden">{busy && <div className="scan absolute inset-y-0 w-1/3 bg-waste" />}</div>
      </header>

      <main className="wrap pb-24">
        {busy && (
          <div className="num border-b border-line py-4 text-[12.5px] text-dim">
            {busy} oxunur və təhlil edilir, {n1(elapsed)} s
          </div>
        )}
        {err && (
          <div className="border-b border-line py-4 text-[13.5px]">
            <span className="text-waste">Fayl oxunmadı.</span> <span className="text-dim">{err}</span>
          </div>
        )}

        {!run && !busy && <AtRest drag={drag} onSample={() => go("Nümunə: A binası 2025", () => analyzeSample(tariff))} />}

        {run && !busy && (
          <>
            <Headline r={run} scenario={scenario} />

            <div className="mt-16 flex flex-col gap-20">
              <Section index="01" title="Tapıntılar" aside={<ExportLinks r={run} />}>
                <FindingsSheet r={run} selected={sel} onSelect={select} scenario={scenario} />
                {run.issues.length > 0 && <div className="mt-4 text-[12.5px] text-warn">{run.issues.join(". ")}</div>}
              </Section>

              <div ref={evidenceRef} className="scroll-mt-24">
                {finding && (
                  <Section index="02" title="Sübut">
                    <Evidence f={finding} scenario={scenario} />
                  </Section>
                )}
              </div>

              <Section index="03" title="İl ərzində">
                <p className="m-0 mb-6 max-w-[70ch] leading-relaxed text-dim">
                  Hər sütun bir gündür. Qırıq xətt kölgə binadır: həmin havada, həmin sayda insanla binanın sərf etməli olduğu enerji.
                  Tapıntı günlərində bu xəttdən yuxarı qalan hissə qırmızıdır. Mötərizəyə basanda tapıntı açılır.
                </p>
                <YearStrip daily={run.daily} spans={run.findings.filter((f) => f.kind !== "nonwork_uplift" && f.detail.n_days !== 1).slice(0, 10).map(({ id, start, end }) => ({ id, start, end }))} selected={sel} onSelect={select} />
                <div className="label mt-12 mb-3">Gün və saat üzrə kənarlaşma</div>
                <Heatmap dates={run.heatmap.dates} z={run.heatmap.z} theme={theme} />
              </Section>

              <Section index="04" title="Qənaət">
                <Replay r={run} scenario={scenario} setScenario={setScenario} />
              </Section>

              <Section index="05" title="Sual">
                <Ask runId={run.run_id} focus={sel} llm={llm} />
              </Section>
            </div>
          </>
        )}
      </main>

      <footer className="no-print border-t border-line">
        <div className="wrap flex flex-wrap justify-between gap-4 py-6 text-[12px] text-faint">
          <span>Energy360. SOCAR Energy AI Hackathon, 2026.</span>
          <span>Hesablama bu kompüterdə aparılır.</span>
        </div>
      </footer>
    </div>
  );
}

function Headline({ r, scenario }: { r: RunResult; scenario: Scenario }) {
  const s = r.summary;
  const figures = [
    { v: n0(r.meta.total_kwh), u: "kVt·saat", l: "İllik sərf" },
    { v: n0(s.waste_kwh), u: `kVt·saat, ${n1(s.waste_pct)} %`, l: "Artıq sərf", waste: true },
    { v: n0(s.saved_kwh[scenario]), u: "kVt·saat/il", l: "Qarşısı alınardı" },
    { v: n0(s.saved_azn[scenario]), u: "AZN/il", l: "Pulla" },
  ];
  return (
    <section className="pt-14">
      <div className="label mb-5">{(r.meta.name ?? r.source).replace(/\s+[—–-]\s+/g, ", ")}</div>
      <h1 className="display m-0 max-w-[18ch] text-[clamp(40px,5vw,68px)]">
        <span className="num font-light text-waste">{n0(s.waste_kwh)}</span> kVt·saat boşuna sərf olunub.
      </h1>
      <p className="mt-5 max-w-[64ch] text-[16px] leading-relaxed text-dim">
        {r.findings.length} hadisə tapıldı. Sentinel binada işləsəydi, xəbərdarlıqdan sonra bunun {n0(s.saved_kwh[scenario])} kVt·saatının
        qarşısı alınardı. Hesab {String(s.tariff_azn_per_kwh).replace(".", ",")} AZN/kVt·saat tarifi ilədir.
      </p>
      <div className="mt-12 grid grid-cols-2 border-y border-line lg:grid-cols-4">
        {figures.map((f, i) => (
          <div key={f.l} className={cn("py-5 pr-6", i > 0 && "lg:border-l lg:border-line lg:pl-6", i % 2 === 1 && "border-l border-line pl-6 lg:pl-6")}>
            <div className="label mb-2">{f.l}</div>
            <div className={cn("num text-[30px] leading-none font-light tracking-tight", f.waste && "text-waste")}>{f.v}</div>
            <div className="num mt-2 text-[11.5px] text-faint">{f.u}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

function AtRest({ drag, onSample }: { drag: boolean; onSample: () => void }) {
  const columns = ["Tarix", "Saat", "Elektrik enerjisi sərfiyyatı (kVt·saat)", "İş / qeyri-iş günü", "Xarici temperatur (°C)", "İşçi / istifadəçi sayı"];
  return (
    <section className="grid gap-x-16 gap-y-12 pt-16 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
      <div>
        <div className="label mb-5">Sayğacdan israfa</div>
        <h1 className="display m-0 max-w-[16ch] text-[clamp(40px,5vw,68px)]">Binanın saatlıq sayğac faylını açın.</h1>
        <p className="mt-6 max-w-[60ch] text-[16px] leading-relaxed text-dim">
          Sentinel hər saat üçün kölgə bina qurur: həmin havada, həmin sayda insanla, həmin təqvim günündə binanın nə qədər sərf
          etməli olduğu. Ondan yuxarı qalan sərf dövrlərə bölünür, səbəbi və iş sifarişi yazılır, rəsmi cədvələ çıxarılır.
        </p>
        <div className="mt-10 flex flex-wrap gap-3">
          <label htmlFor={FILE_INPUT} className={buttonClass("primary", "cursor-pointer")}>
            Fayl yüklə
          </label>
          <button type="button" className={buttonClass("secondary")} onClick={onSample}>
            Nümunə: A binası, 2025
          </button>
        </div>
      </div>
      <label
        htmlFor={FILE_INPUT}
        className={cn("flex cursor-pointer flex-col justify-between border border-dashed p-6 transition-colors", drag ? "border-waste bg-waste-soft" : "border-line-strong hover:border-text")}
      >
        <div>
          <div className="label mb-4">Faylı bura atın</div>
          <div className="text-dim">Excel (.xlsx) və ya CSV, bir il, saatlıq. Gözlənilən sütunlar:</div>
          <ul className="num m-0 mt-4 list-none p-0 text-[12.5px]">
            {columns.map((c) => (
              <li key={c} className="border-b border-line py-2">
                {c}
              </li>
            ))}
          </ul>
        </div>
        <div className="mt-6 text-[12px] text-faint">Başlıq sətri və sütun sırası fərqli ola bilər; fayl məzmuna görə oxunur.</div>
      </label>
    </section>
  );
}
