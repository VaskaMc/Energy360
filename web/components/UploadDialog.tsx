"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { get } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button, Dialog, Label, Notice, cx } from "./ui";

function FilePick({
  id,
  label,
  hint,
  file,
  onFile,
  required,
}: {
  id: string;
  label: string;
  hint: string;
  file: File | null;
  onFile: (f: File | null) => void;
  required?: boolean;
}) {
  const [over, setOver] = useState(false);
  return (
    <div>
      <Label htmlFor={id}>
        {label} {!required && <span className="font-normal text-ink-4">(istəyə bağlı)</span>}
      </Label>
      <label
        htmlFor={id}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          onFile(e.dataTransfer.files?.[0] ?? null);
        }}
        className={cx(
          "flex cursor-pointer items-center gap-3 border border-dashed px-4 py-3.5 transition-colors",
          over ? "border-accent bg-accent-weak" : "border-line-strong hover:bg-sunken",
        )}
      >
        <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" className="shrink-0 text-ink-3" aria-hidden>
          <path d="M5 2.5h6.5L15.5 6.5V17a.5.5 0 01-.5.5H5a.5.5 0 01-.5-.5V3a.5.5 0 01.5-.5z" />
          <path d="M11.5 2.5v4h4" />
        </svg>
        <span className="min-w-0">
          <span className="block truncate text-[14px] font-medium text-ink">{file ? file.name : "Faylı seçin və ya bura atın"}</span>
          <span className="block text-[12.5px] text-ink-3">{file ? `${Math.round(file.size / 1024)} KB` : hint}</span>
        </span>
      </label>
      <input id={id} type="file" accept=".xlsx" className="sr-only" onChange={(e) => onFile(e.target.files?.[0] ?? null)} />
    </div>
  );
}

type Stage = "upload" | "read" | "baseline" | "findings" | "savings" | "save" | "done";
type Progress = { stage: Stage; done: number; total: number };

const STAGES: { key: Stage; label: string; hint: string }[] = [
  { key: "upload", label: "Fayl göndərilir", hint: "Fayl yalnız bu serverə gedir" },
  { key: "read", label: "Fayl oxunur", hint: "Başlıq, saatlar və vahidlər yoxlanır; çatışan saatlar qeyd olunur" },
  { key: "baseline", label: "Kölgə bina qurulur", hint: "Hər ay qalan aylardan öyrənilir: model qiymətləndirdiyi ayı görmür" },
  { key: "findings", label: "Artıq sərfiyyat axtarılır", hint: "Dövrlər, günün hissəsi və ehtimal olunan səbəb" },
  { key: "savings", label: "Qənaət hesablanır", hint: "Avadanlıq bölgüsü və ssenarilər" },
  { key: "save", label: "Nəticə saxlanılır", hint: "Mühəndis qərarları üçün" },
];

function newId() {
  try {
    return crypto.randomUUID();
  } catch {
    return Math.random().toString(36).slice(2) + Date.now().toString(36);
  }
}

/** Polls the server's stage for this run; before the request arrives the server answers 404, which just means "still uploading".
 * Also remembers how many calendar months the baseline holds out, to label the finished step. */
function useServerProgress(id: string | null) {
  const [st, setSt] = useState<{ id: string; p: Progress; months: number } | null>(null);
  useEffect(() => {
    if (!id) return;
    let alive = true;
    const tick = async () => {
      try {
        const p = await get<Progress>(`/api/progress/${id}`);
        if (alive) setSt((o) => ({ id, p, months: p.stage === "baseline" ? p.total : o?.id === id ? o.months : 0 }));
      } catch {
        /* not started yet, or finished and forgotten */
      }
    };
    const t = setInterval(tick, 250);
    tick();
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [id]);
  return st && st.id === id ? st : null;
}

/** Seconds since this run started; keeps the last value once the run has finished. */
function useElapsed(id: string | null, running: boolean) {
  const [st, setSt] = useState<{ id: string; s: number } | null>(null);
  useEffect(() => {
    if (!id || !running) return;
    const start = performance.now();
    const t = setInterval(() => setSt({ id, s: (performance.now() - start) / 1000 }), 100);
    return () => clearInterval(t);
  }, [id, running]);
  return st && st.id === id ? st.s : 0;
}

function Mark({ state }: { state: "done" | "active" | "todo" }) {
  if (state === "done")
    return (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="text-ok" aria-hidden>
        <path d="M3.5 8.5l3 3 6-7" />
      </svg>
    );
  if (state === "active") return <span className="motion-pulse block h-2 w-2 rounded-full bg-mercan" aria-hidden />;
  return <span className="block h-2 w-2 rounded-full border border-line-strong" aria-hidden />;
}

function AnalysisProgress({
  progress,
  months,
  finished,
  sample,
  elapsed,
}: {
  progress: Progress | null;
  months: number;
  finished: boolean;
  sample: boolean;
  elapsed: number;
}) {
  const stages = sample ? STAGES.slice(1) : STAGES;
  const current = finished ? stages.length : Math.max(0, stages.findIndex((s) => s.key === (progress?.stage ?? stages[0].key)));
  const at = progress?.stage === "done" ? stages.length : current;
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <p className="eyebrow text-ink-3">{finished ? "Hazırdır" : "Təhlil gedir"}</p>
        <p className="tabular-nums text-[13px] text-ink-3" aria-live="off">
          {elapsed.toFixed(1).replace(".", ",")} san
        </p>
      </div>
      <ol className="mt-4 border-t border-line" aria-live="polite">
        {stages.map((s, i) => {
          const state = i < at ? "done" : i === at ? "active" : "todo";
          const fold = s.key === "baseline" && progress?.stage === "baseline" ? progress : null;
          return (
            <li key={s.key} className="grid grid-cols-[20px_1fr_auto] items-start gap-x-3 border-b border-line py-3">
              <span className="flex h-5 items-center justify-center">
                <Mark state={state} />
              </span>
              <span className="min-w-0">
                <span className={cx("block text-[15px]", state === "todo" ? "text-ink-4" : "text-ink")}>{s.label}</span>
                {state === "active" && <span className="mt-0.5 block text-[12.5px] text-ink-3">{s.hint}</span>}
                {state === "active" && fold && fold.total > 0 && (
                  <span className="mt-2 block h-[3px] bg-line" aria-hidden>
                    <span className="block h-full bg-mercan transition-[width] duration-200" style={{ width: `${(fold.done / fold.total) * 100}%` }} />
                  </span>
                )}
              </span>
              <span className="tabular-nums pt-0.5 text-[12.5px] text-ink-3">
                {s.key === "baseline" && (fold ? `${fold.done} / ${fold.total} ay` : state === "done" && months ? `${months} ay` : "")}
              </span>
            </li>
          );
        })}
      </ol>
      <span className="sr-only">{finished ? "Təhlil bitdi" : stages[Math.min(at, stages.length - 1)].label}</span>
    </div>
  );
}

export function UploadDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { buildings, buildingId, upload, runSample, createBuilding, uploadIntent } = useApp();
  const [hourly, setHourly] = useState<File | null>(null);
  const [equipment, setEquipment] = useState<File | null>(null);
  const [target, setTarget] = useState<string>("current");
  const [newName, setNewName] = useState("");
  const [run, setRun] = useState<{ id: string; sample: boolean } | null>(null);
  const [finished, setFinished] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const server = useServerProgress(run && !finished ? run.id : null);
  const elapsed = useElapsed(run?.id ?? null, !!run && !finished);
  const started = useRef(false);

  const go = useCallback(
    async (sample: boolean) => {
      if (!sample && !hourly) return;
      const id = newId();
      setErr(null);
      setFinished(false);
      setRun({ id, sample });
      try {
        let bid = target === "current" ? buildingId : target;
        if (target === "new") bid = await createBuilding({ name: newName.trim() || (sample ? "Nümunə bina" : "Yeni bina") });
        if (!bid) throw new Error("Bina seçilməyib");
        if (sample) await runSample(bid, id);
        else await upload(bid, hourly as File, equipment, id);
        setFinished(true);
        setHourly(null);
        setEquipment(null);
        setTimeout(() => {
          setRun(null);
          setFinished(false);
          onClose();
        }, 700);
      } catch (e) {
        setRun(null);
        setErr(e instanceof Error ? e.message : String(e));
      }
    },
    [hourly, equipment, target, newName, buildingId, createBuilding, runSample, upload, onClose],
  );

  // opened from a demo button: start right away, once per opening
  useEffect(() => {
    if (!open) {
      started.current = false;
      return;
    }
    if (uploadIntent === "sample" && !started.current && !run) {
      started.current = true;
      go(true);
    }
  }, [open, uploadIntent, run, go]);

  const busy = !!run;

  return (
    <Dialog open={open} onClose={onClose} title={run?.sample ? "Demo məlumatı: təşkilatçıların 2025 faylı" : "Sayğac faylını yüklə"}>
      {run ? (
        <AnalysisProgress progress={server?.p ?? null} months={server?.months ?? 0} finished={finished} sample={run.sample} elapsed={elapsed} />
      ) : (
        <div className="space-y-4">
          <FilePick
            id="up-hourly"
            label="Saatlıq sayğac faylı"
            hint="Excel (.xlsx): tarix, saat, kVt·saat, temperatur, doluluq"
            file={hourly}
            onFile={setHourly}
            required
          />
          <FilePick
            id="up-equipment"
            label="Avadanlıq üzrə illik sərfiyyat"
            hint="Səbəbi avadanlığa bağlamaq və simulyator üçün"
            file={equipment}
            onFile={setEquipment}
          />
          {buildings.length > 1 ? (
            <div>
              <Label htmlFor="up-building">Bina</Label>
              <select id="up-building" className="select w-full" value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="current">{buildings.find((b) => b.building_id === buildingId)?.name ?? "Cari bina"}</option>
                {buildings
                  .filter((b) => b.building_id !== buildingId)
                  .map((b) => (
                    <option key={b.building_id} value={b.building_id}>
                      {b.name}
                    </option>
                  ))}
                <option value="new">+ Yeni bina</option>
              </select>
              {target === "new" && (
                <input className="field mt-2" placeholder="Binanın adı" value={newName} onChange={(e) => setNewName(e.target.value)} />
              )}
            </div>
          ) : target === "new" ? (
            <div>
              <Label htmlFor="up-newname">Yeni binanın adı</Label>
              <input id="up-newname" className="field" placeholder="Boş qalsa, faylda yazılan ad götürülür" value={newName} onChange={(e) => setNewName(e.target.value)} />
            </div>
          ) : null}
          {err && <Notice tone="error">{err}</Notice>}
          {buildings.length > 0 && target !== "new" && (
            <p className="text-[13px] text-ink-3">
              Binanın adı faylda yazılan addan götürülür.{" "}
              <button type="button" className="hit text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan" onClick={() => setTarget("new")}>
                Başqa bina üçün yükləyin
              </button>
            </p>
          )}
          <p className="text-[13px] text-ink-3">
            Təhlil bir neçə saniyə çəkir. Fayl strukturu fərqli olsa da (başlıq sətri yerini dəyişib, saatlar çatışmır) oxunur və düzəlişlər göstərilir.
          </p>
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="ghost" onClick={onClose} disabled={busy}>
              Ləğv et
            </Button>
            <Button variant="primary" onClick={() => go(false)} disabled={!hourly || busy}>
              Təhlil et
            </Button>
          </div>
          <button
            type="button"
            onClick={() => go(true)}
            disabled={busy}
            className="group flex w-full items-center justify-between gap-4 border-t border-line pt-4 text-left text-[13px] text-ink-3 hover:text-ink"
          >
            <span>
              <span className="eyebrow block text-ink">Faylınız yoxdur? Demo məlumatını yükləyin</span>
              <span className="mt-1 block">Təşkilatçıların 2025 faylı: 8 760 saat, avadanlıq bölgüsü ilə</span>
            </span>
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.2" className="shrink-0 transition-transform group-hover:translate-x-1" aria-hidden>
              <path d="M2 7h10M8 3l4 4-4 4" />
            </svg>
          </button>
        </div>
      )}
    </Dialog>
  );
}
