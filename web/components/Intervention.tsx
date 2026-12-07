"use client";

import { useState } from "react";
import { post } from "@/lib/api";
import { useApp } from "@/lib/store";
import type { Episode, EpisodeDetail, Intervention as Rec } from "@/lib/types";
import { azn, dateTime, kwh, pct } from "@/lib/format";
import { Button, Label, Notice } from "./ui";

const EQUIPMENT: Record<string, string> = {
  cooling: "Çiller / VRF",
  air: "AHU ventilyasiyası",
  heat: "İsitmə / qızdırıcı",
  lighting: "İşıqlandırma",
  plug: "Rozetka yükləri",
  other: "Digər",
};
const CHECKS = ["Şərait", "Alt-sayğac", "BMS / iş jurnalı", "Yerində yoxlama"];

function guessEquipment(e: Episode) {
  const c = e.cause_class;
  if (c.startsWith("CHILLER") || c === "NIGHT_COOLING_ON" || c === "CHANGEOVER_OVERLAP") return "cooling";
  if (c === "HEATING_OVERRUN" || c === "NIGHT_HEATING_ON") return "heat";
  if (c === "PLUG_HEATERS") return "plug";
  if (c === "NONWORK_SETBACK" || c === "EARLY_START" || c === "EVENING_OVERRUN" || c === "ALLDAY_ON") return "air";
  return "other";
}

type M = {
  status: string;
  baseline_kwh?: number;
  actual_kwh?: number;
  savings_kwh?: number;
  net_azn?: number;
  coverage?: number;
  matched_hours?: number;
  weak_signal?: boolean;
};

function Measurement({ m }: { m: M }) {
  if (m.status === "measured")
    return (
      <div className="mt-2 grid grid-cols-3 gap-3 rounded-lg bg-sunken p-3 text-[13px]">
        <div>
          <p className="text-ink-3">Ölçülmüş qənaət</p>
          <p className={`num text-[15px] font-semibold ${(m.savings_kwh ?? 0) >= 0 ? "text-ok" : "text-waste"}`}>{kwh(m.savings_kwh ?? 0)}</p>
        </div>
        <div>
          <p className="text-ink-3">Pulla</p>
          <p className="num text-[15px] font-semibold">{azn(m.net_azn ?? 0, 2)}</p>
        </div>
        <div>
          <p className="text-ink-3">Əhatə</p>
          <p className="num text-[15px] font-semibold">{pct(m.coverage ?? 0, 0)}</p>
        </div>
        {m.weak_signal && <p className="col-span-3 text-ink-3">Fərq oxşar saatların adi dəyişkənliyi daxilindədir; nəticə hələ zəifdir.</p>}
      </div>
    );
  const text: Record<string, string> = {
    diagnosed: "Diaqnostika qeyd edilib. Düzəliş tarixi daxil edildikdən sonra ölçmə başlayır.",
    pending: "Düzəlişdən sonrakı tam dövr üçün sayğac məlumatı gözlənilir.",
    insufficient: "Müqayisə üçün oxşar saatların payı 80 %-dən azdır; qənaət hesablanmadı.",
  };
  return <p className="mt-1 text-[13px] text-ink-3">{text[m.status] ?? m.status}</p>;
}

export function InterventionSection({ detail, onSaved }: { detail: EpisodeDetail; onSaved: () => void }) {
  const { me, summary, analysisId, analyses } = useApp();
  const records = (summary?.interventions ?? []).filter((r) => r.ep_id === detail.ep_id).sort((a, b) => b.version - a.version);
  const last = records[0] as (Rec & { checks?: string[]; days?: number; post_id?: string; protected?: boolean }) | undefined;
  const approved = detail.decision?.status === "approved";
  const canWrite = me?.role === "engineer" && approved;
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async (ev: React.FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    const f = new FormData(ev.currentTarget);
    const body = {
      version: last?.version ?? 0,
      decision_version: detail.decision?.version ?? 1,
      route: f.get("route"),
      equipment: f.get("equipment"),
      notice: f.get("notice") + ":00+04:00",
      diagnosis: f.get("diagnosis") + ":00+04:00",
      completion: f.get("completion") ? f.get("completion") + ":00+04:00" : null,
      action: f.get("action"),
      checks: CHECKS.map((_, i) => String(f.get("check" + i) ?? "")),
      protected: f.get("protected") === "on",
      days: Number(f.get("days")),
      post_id: f.get("post_id") || analysisId,
    };
    setBusy(true);
    setErr(null);
    try {
      await post(`/api/analyses/${analysisId}/episodes/${detail.ep_id}/intervention`, body);
      setOpen(false);
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section>
      <h3 className="mb-2 text-[14px] font-semibold">Müdaxilə və ölçülən qənaət</h3>
      {records.length === 0 && <p className="text-[13.5px] text-ink-3">Hələ müdaxilə qeyd edilməyib.</p>}
      {records.map((r) => (
        <div key={r.version} className="mb-2 rounded-lg border border-line p-3">
          <p className="text-[13.5px] font-medium">
            {EQUIPMENT[r.equipment] ?? r.equipment} · {r.route === "site" ? "yerində" : "BMS ilə"} · v{r.version}
          </p>
          <p className="text-[13px] text-ink-3">
            Bildiriş {dateTime(r.notice)} · düzəliş {r.completion ? dateTime(r.completion) : "gözlənilir"}
          </p>
          <p className="mt-1 text-[13.5px] text-ink-2">{r.action}</p>
          {r.measurement && <Measurement m={r.measurement as M} />}
        </div>
      ))}
      {!canWrite && (
        <p className="text-[13px] text-ink-4">
          {approved ? "Müdaxiləni yalnız baş mühəndis qeyd edə bilər." : "Müdaxilə tapıntı təsdiqləndikdən sonra qeyd edilir."}
        </p>
      )}
      {canWrite && !open && (
        <Button size="sm" onClick={() => setOpen(true)}>
          {last ? "Qeydi yenilə və yenidən ölç" : "Müdaxiləni qeyd et"}
        </Button>
      )}
      {canWrite && open && (
        <form onSubmit={submit} className="mt-2 space-y-3 rounded-lg border border-line p-4">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Avadanlıq</Label>
              <select name="equipment" className="select w-full" defaultValue={last?.equipment ?? guessEquipment(detail)}>
                {Object.entries(EQUIPMENT).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <Label>Müdaxilə növü</Label>
              <select name="route" className="select w-full" defaultValue={last?.route ?? "site"}>
                <option value="site">Yerində</option>
                <option value="bms">BMS ilə uzaqdan</option>
              </select>
            </div>
            {(["notice", "diagnosis", "completion"] as const).map((k, i) => (
              <div key={k} className={k === "completion" ? "col-span-2" : ""}>
                <Label>{["Bildiriş", "Diaqnostika", "Düzəliş (bitməyibsə boş saxlayın)"][i]}</Label>
                <input
                  type="datetime-local"
                  name={k}
                  required={k !== "completion"}
                  className="field"
                  defaultValue={(last?.[k] as string | null | undefined)?.slice(0, 16) ?? ""}
                />
              </div>
            ))}
          </div>
          {CHECKS.map((c, i) => (
            <div key={c}>
              <Label>
                {i + 1}. {c}
              </Label>
              <input name={"check" + i} required minLength={2} maxLength={500} className="field" placeholder="Nəticə və ya niyə mümkün olmadı" defaultValue={last?.checks?.[i] ?? ""} />
            </div>
          ))}
          <div>
            <Label>Görülən iş və sübut</Label>
            <textarea name="action" required minLength={4} maxLength={600} rows={2} className="field" defaultValue={last?.action ?? ""} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Ölçmə müddəti</Label>
              <select name="days" className="select w-full" defaultValue={String(last?.days ?? 7)}>
                <option value="7">7 gün</option>
                <option value="14">14 gün</option>
                <option value="28">28 gün</option>
              </select>
            </div>
            <div>
              <Label>Sonrakı ölçülər</Label>
              <select name="post_id" className="select w-full" defaultValue={last?.post_id ?? analysisId ?? ""}>
                {analyses.map((a) => (
                  <option key={a.analysis_id} value={a.analysis_id}>
                    {dateTime(a.created_at)} · {a.sha256.slice(0, 8)}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <label className="flex items-center gap-2 text-[13.5px]">
            <input type="checkbox" name="protected" required defaultChecked={last?.protected} /> Qorunan yüklər və komfort yoxlanılıb
          </label>
          <p className="text-[12.5px] text-ink-3">
            Qənaət düzəlişdən sonrakı hər saatı əvvəlki 365 gündə eyni saat və rejimdə, ±4 °C və ±20 % doluluq daxilində olan 3–15 oxşar saatın
            medianı ilə müqayisə edərək ölçülür. Əhatə ən azı 80 % olmalıdır.
          </p>
          {err && <Notice tone="error">{err}</Notice>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              Ləğv et
            </Button>
            <Button type="submit" variant="primary" disabled={busy}>
              {busy ? "Yazılır…" : "Jurnala yaz və ölç"}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
