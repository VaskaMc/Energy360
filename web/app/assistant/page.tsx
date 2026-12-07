"use client";

import { useEffect, useRef, useState } from "react";
import { post } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button, Card, Empty } from "@/components/ui";

interface Answer {
  text: string;
  steps?: string[];
  episode_ids?: number[];
  source: string;
}

const SUGGEST = [
  "Ən böyük artıq sərfiyyat hansıdır?",
  "İyul ayında nə baş verib?",
  "Həftəsonu itkisini necə azaldaq?",
  "Bütün təkliflər həyata keçsə nə qədər qənaət olar?",
  "Soyutma ilə bağlı nə tapılıb?",
];

export default function AssistantPage() {
  const { analysisId, summary } = useApp();
  const [log, setLog] = useState<{ q: string; a?: Answer; err?: string }[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [log]);

  if (!summary) return <Empty title="Əvvəlcə fayl yükləyin" body="Köməkçi cari təhlilin rəqəmləri əsasında cavab verir." />;

  const ask = async (text: string) => {
    if (!text.trim() || busy) return;
    setQ("");
    setBusy(true);
    setLog((l) => [...l, { q: text }]);
    try {
      const a = await post<Answer>(`/api/analyses/${analysisId}/ask`, { question: text });
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, a } : x)));
    } catch (e) {
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, err: e instanceof Error ? e.message : String(e) } : x)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-[820px] space-y-5">
      <div>
        <h1 className="text-[22px] font-semibold tracking-[-0.01em]">Köməkçi</h1>
        <p className="mt-1 text-ink-2">
          Sualı Azərbaycan dilində yazın. Rəqəmləri server hesablayır, model yalnız izah edir. Model yerli işləyir (Qwen, Ollama): binanın məlumatı kənara
          çıxmır. Model əlçatan olmadıqda qaydalara əsaslanan cavab verilir.
        </p>
      </div>
      <Card className="min-h-[360px] p-6">
        {log.length === 0 && (
          <div>
            <p className="mb-3 text-[13.5px] text-ink-3">Nümunə suallar</p>
            <div className="flex flex-wrap gap-2">
              {SUGGEST.map((s) => (
                <button key={s} onClick={() => ask(s)} className="rounded-full border border-line-strong px-3.5 py-1.5 text-[13.5px] text-ink-2 hover:bg-sunken hover:text-ink">
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="space-y-5">
          {log.map((m, i) => (
            <div key={i} className="space-y-2">
              <p className="ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-[14.5px] text-white">{m.q}</p>
              {m.a && (
                <div className="max-w-[90%] rounded-2xl rounded-bl-md bg-sunken px-4 py-3 text-[14.5px] text-ink">
                  <p>{m.a.text}</p>
                  {m.a.steps && m.a.steps.length > 0 && (
                    <ol className="mt-2 list-decimal space-y-1 pl-5 text-ink-2">
                      {m.a.steps.map((s, k) => (
                        <li key={k}>{s}</li>
                      ))}
                    </ol>
                  )}
                  <p className="mt-2 text-[12px] text-ink-4">{m.a.source === "rules" ? "qaydalar əsasında" : `model: ${m.a.source}`}</p>
                </div>
              )}
              {m.err && <p className="text-[13.5px] text-waste">{m.err}</p>}
              {!m.a && !m.err && <p className="text-[13.5px] text-ink-4">Cavab hazırlanır…</p>}
            </div>
          ))}
        </div>
        <div ref={end} />
      </Card>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          ask(q);
        }}
      >
        <input className="field h-11" placeholder="Sualınızı yazın…" value={q} onChange={(e) => setQ(e.target.value)} maxLength={500} />
        <Button variant="primary" className="h-11" disabled={busy || q.trim().length < 2}>
          Göndər
        </Button>
      </form>
    </div>
  );
}
