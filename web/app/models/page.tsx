"use client";

import { useCallback, useEffect, useState } from "react";
import { download, get, post } from "@/lib/api";
import { dateTime, num, pctPoints } from "@/lib/format";
import { useApp } from "@/lib/store";
import type { ModelEntry } from "@/lib/types";
import { Button, Card, Empty, Label, Notice, PageHeader, Segmented, cx } from "@/components/ui";

const KIND: Record<ModelEntry["kind"], string> = {
  builtin: "Energy360",
  onnx: "ONNX fayl",
  endpoint: "HTTPS servis",
  csv: "CSV proqnoz",
};

export default function ModelsPage() {
  const { analysisId, summary, me, reloadAll } = useApp();
  const [rows, setRows] = useState<ModelEntry[] | null>(null);
  const [missing, setMissing] = useState(false);
  const [kind, setKind] = useState<"onnx" | "endpoint" | "csv">("onnx");
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "info" | "error"; text: string } | null>(null);

  const load = useCallback(() => {
    if (!analysisId) return;
    get<ModelEntry[]>(`/api/analyses/${analysisId}/models`)
      .then((r) => {
        setRows(r);
        setMissing(false);
      })
      .catch(() => setMissing(true));
  }, [analysisId]);
  useEffect(() => {
    load();
  }, [load]);

  if (!summary) return <Empty title="Əvvəlcə fayl yükləyin" body="Modellər eyni binanın eyni saatları üzərində müqayisə olunur." />;
  const canAdd = me?.role === "engineer" || me?.role === "analyst";

  const add = async () => {
    const fd = new FormData();
    fd.append("kind", kind);
    fd.append("name", name.trim() || KIND[kind]);
    if (kind === "endpoint") fd.append("url", url.trim());
    else if (file) fd.append("file", file);
    setBusy(true);
    setMsg(null);
    try {
      await post(`/api/analyses/${analysisId}/models`, fd);
      setName("");
      setFile(null);
      setUrl("");
      setMsg({ tone: "info", text: "Model yoxlanıldı və cədvələ əlavə edildi." });
      load();
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  const activate = async (m: ModelEntry) => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await post<{ analysis_id: string }>(`/api/analyses/${analysisId}/models/${m.model_id}/activate`);
      await reloadAll(r.analysis_id);
      setMsg({ tone: "info", text: `Tapıntılar "${m.name}" modeli ilə yenidən hesablandı. Yeni təhlil açıldı.` });
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  const best = rows?.[0];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Öz modelinizi gətirin."
        sub="Bütün modellər eyni binanın, anomaliya olmayan eyni saatları üzərində yoxlanılır. Ən dəqiqini seçib tapıntıları onunla yenidən hesablayın."
      />

      {missing && <Notice tone="info">Model müqayisəsi xidməti bu serverdə hələ aktiv deyil.</Notice>}
      {msg && <Notice tone={msg.tone}>{msg.text}</Notice>}

      {rows && (
        <Card>
          <div className="border-b border-line px-5 py-4 sm:px-6">
            <h2 className="text-[22px] font-light">Müqayisə</h2>
            <p className="text-[13px] text-ink-3">
              Tapıntıları tapan baza modelləri: hər ay qalan aylardan öyrənilib, bütün il üzrə yoxlanılır. Proqnoz səhifəsindəki ayrıca
              proqnoz modeli yalnız görmədiyi son iki ayda yoxlanılır, ona görə rəqəmi fərqlidir. Kiçik CV(RMSE) daha yaxşıdır; saatlıq məlumat
              üçün hədd 30 %, NMBE üçün ±10 %.
            </p>
          </div>
          {/* Phones: each model as a block, its five numbers in a small grid */}
          <ul className="md:hidden">
            {rows.map((m) => (
              <li key={m.model_id} className={cx("border-b border-line px-5 py-4 last:border-0", m.active && "bg-accent-weak/50")}>
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <p className="font-medium">
                      {m.name} {m === best && <span className="ml-1.5 text-[12px] font-medium text-ok">ən dəqiq</span>}
                    </p>
                    <p className="text-[12.5px] text-ink-3">
                      {KIND[m.kind]}
                      {m.kind !== "builtin" && ` · ${dateTime(m.created_at)}`}
                    </p>
                  </div>
                  {m.active ? (
                    <span className="shrink-0 text-[13px] font-medium text-accent">aktiv</span>
                  ) : (
                    canAdd && (
                      <Button size="sm" className="shrink-0" disabled={busy} onClick={() => activate(m)}>
                        Bununla hesabla
                      </Button>
                    )
                  )}
                </div>
                <dl className="mt-3 grid grid-cols-3 gap-x-4 gap-y-2 text-[13.5px]">
                  {[
                    { k: "CV(RMSE)", v: pctPoints(m.cv_rmse, 1), warn: m.cv_rmse > 30 },
                    { k: "NMBE", v: pctPoints(m.nmbe, 1), warn: Math.abs(m.nmbe) > 10 },
                    { k: "MAE, kVt·s", v: num(m.mae, 1) },
                    { k: "R²", v: num(m.r2, 3) },
                    { k: "Saat", v: num(m.n_hours) },
                  ].map((x) => (
                    <div key={x.k}>
                      <dt className="text-[12px] text-ink-4">{x.k}</dt>
                      <dd className={cx("num", x.warn && "text-warn")}>{x.v}</dd>
                    </div>
                  ))}
                </dl>
              </li>
            ))}
          </ul>
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full min-w-[760px] text-left text-[13.5px]">
              <thead className="text-[12.5px] text-ink-3">
                <tr className="border-b border-line">
                  <th className="px-6 py-2.5 font-medium">Model</th>
                  <th className="px-3 py-2.5 text-right font-medium">CV(RMSE)</th>
                  <th className="px-3 py-2.5 text-right font-medium">NMBE</th>
                  <th className="px-3 py-2.5 text-right font-medium">MAE, kVt·s</th>
                  <th className="px-3 py-2.5 text-right font-medium">R²</th>
                  <th className="px-3 py-2.5 text-right font-medium">Saat</th>
                  <th className="px-6 py-2.5" />
                </tr>
              </thead>
              <tbody>
                {rows.map((m) => (
                  <tr key={m.model_id} className={cx("border-b border-line last:border-0", m.active && "bg-accent-weak/50")}>
                    <td className="px-6 py-3">
                      <p className="font-medium">
                        {m.name} {m === best && <span className="ml-1.5 text-[12px] font-medium text-ok">ən dəqiq</span>}
                      </p>
                      <p className="text-[12.5px] text-ink-3">
                        {KIND[m.kind]}
                        {m.kind !== "builtin" && ` · ${dateTime(m.created_at)}`}
                      </p>
                    </td>
                    <td className={cx("num px-3 py-3 text-right font-medium", m.cv_rmse > 30 && "text-warn")}>{pctPoints(m.cv_rmse, 1)}</td>
                    <td className={cx("num px-3 py-3 text-right", Math.abs(m.nmbe) > 10 && "text-warn")}>{pctPoints(m.nmbe, 1)}</td>
                    <td className="num px-3 py-3 text-right">{num(m.mae, 1)}</td>
                    <td className="num px-3 py-3 text-right">{num(m.r2, 3)}</td>
                    <td className="num px-3 py-3 text-right text-ink-3">{num(m.n_hours)}</td>
                    <td className="px-6 py-3 text-right">
                      {m.active ? (
                        <span className="text-[13px] font-medium text-accent">aktiv</span>
                      ) : (
                        canAdd && (
                          <Button size="sm" disabled={busy} onClick={() => activate(m)}>
                            Bununla hesabla
                          </Button>
                        )
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {canAdd && !missing && (
        <Card className="p-5 sm:p-7">
          <h2 className="text-[22px] font-light">Model əlavə et</h2>
          <p className="mt-1 text-[13.5px] text-ink-3">
            Giriş: hər saat üçün <code className="font-mono text-[12.5px]">hour, dow, month, is_workday, regime, temperature, occupancy</code> (bu sırada). Çıxış: gözlənilən
            kVt·saat. Python pickle faylları qəbul edilmir (təhlükəsizlik).
          </p>
          <div className="mt-5">
            <Segmented
              value={kind}
              onChange={(k) => {
                setKind(k);
                setFile(null);
              }}
              options={[
                { value: "onnx", label: "ONNX fayl" },
                { value: "endpoint", label: "HTTPS servis" },
                { value: "csv", label: "CSV proqnoz" },
              ]}
            />
          </div>
          <div className="mt-5 grid gap-4 md:grid-cols-2">
            <div>
              <Label htmlFor="m-name">Ad</Label>
              <input id="m-name" className="field" placeholder="məs. SOCAR data komandası, XGBoost v3" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            {kind === "endpoint" ? (
              <div>
                <Label htmlFor="m-url">Ünvan (https)</Label>
                <input id="m-url" className="field" placeholder="https://…/predict" value={url} onChange={(e) => setUrl(e.target.value)} />
              </div>
            ) : (
              <div>
                <Label htmlFor="m-file">{kind === "onnx" ? "ONNX faylı" : "CSV (timestamp, expected_kwh)"}</Label>
                <label
                  htmlFor="m-file"
                  className="flex h-11 cursor-pointer items-center gap-2 border border-dashed border-line-strong px-3 text-[14px] hover:bg-sunken md:h-[38px]"
                >
                  <span className="truncate text-ink">{file ? file.name : "Faylı seçin"}</span>
                  {file && <span className="num shrink-0 text-[12.5px] text-ink-3">{Math.max(1, Math.round(file.size / 1024))} KB</span>}
                </label>
                <input id="m-file" type="file" accept={kind === "onnx" ? ".onnx" : ".csv"} className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              </div>
            )}
          </div>
          <p className="mt-3 text-[13px] text-ink-3">
            {kind === "endpoint" && "Servisə POST {\"features\": [...]} göndərilir (1000 sətirlik hissələrlə), cavab {\"expected_kwh\": [...]} gözlənilir. Limit 10 saniyə."}
            {kind === "csv" && "Şablonu yükləyin, expected_kwh sütununu öz modelinizlə doldurun və geri yükləyin."}
            {kind === "onnx" && "float32 [n, 7] matris, sütunlar yuxarıdakı sırada; regime: 0 iş saatı, 1 qeyri-iş saatı, 2 qeyri-iş günü. Nümunə: ml/examples/gbr_example.onnx."}
          </p>
          <div className="mt-5 flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy || (kind === "endpoint" ? !url : !file)} onClick={add}>
              {busy ? "Yoxlanılır…" : "Yoxla və əlavə et"}
            </Button>
            <Button onClick={() => download(`/api/analyses/${analysisId}/models/template.csv`, "energy360-template.csv")}>Şablon CSV</Button>
          </div>
        </Card>
      )}
    </div>
  );
}
