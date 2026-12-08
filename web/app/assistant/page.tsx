"use client";

import { useEffect, useRef, useState } from "react";
import { post } from "@/lib/api";
import { useApp } from "@/lib/store";
import { Button, Card, Empty, PageHeader } from "@/components/ui";

interface Answer {
  text: string;
  steps?: string[];
  episode_ids?: number[];
  source: string;
}

/** Height of the on-screen keyboard over the page (iOS Safari keeps the layout viewport and shrinks only the visual one;
 *  Android Chrome resizes the page itself because of interactive-widget=resizes-content, so this stays 0 there). */
function useKeyboardInset() {
  const [inset, setInset] = useState(0);
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const on = () => setInset(Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop)));
    vv.addEventListener("resize", on);
    vv.addEventListener("scroll", on);
    return () => {
      vv.removeEventListener("resize", on);
      vv.removeEventListener("scroll", on);
    };
  }, []);
  return inset;
}

const SUGGEST = [
  "Ən böyük artıq sərfiyyat hansıdır?",
  "İyul ayında artıq sərfiyyat nə qədərdir?",
  "Qeyri-iş günlərində artıq sərfiyyat nə qədərdir?",
  "Soyutma üzrə artıq sərfiyyat nə qədərdir?",
  "İllik qənaət potensialı nə qədərdir?",
];

export default function AssistantPage() {
  const { analysisId, summary } = useApp();
  const [log, setLog] = useState<{ q: string; a?: Answer; err?: string }[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const keyboard = useKeyboardInset();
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
      <PageHeader
        title="Binadan soruşun."
        sub="Rəqəmləri server hesablayır, köməkçi yalnız izah edir. Sualı yerli model (Qwen) və ya qaydalar başa düşür: binanın məlumatı kənara çıxmır."
      />
      <Card className="min-h-[240px] p-5 sm:min-h-[360px] sm:p-6">
        {log.length === 0 && (
          <div>
            <p className="mb-3 text-[13.5px] text-ink-3">Nümunə suallar</p>
            <div className="flex flex-wrap gap-2">
              {SUGGEST.map((s) => (
                <button
                  key={s}
                  onClick={() => ask(s)}
                  className="min-h-11 rounded-full border border-line-strong px-4 py-2 text-left text-[14px] text-ink-2 hover:bg-sunken hover:text-ink sm:min-h-0 sm:px-3.5 sm:py-1.5 sm:text-[13.5px]"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="space-y-5">
          {log.map((m, i) => (
            <div key={i} className="space-y-2">
              <p className="ml-auto w-fit max-w-[88%] bg-fill px-4 py-2.5 text-[15px] text-fill-text sm:max-w-[80%] sm:text-[14.5px]">{m.q}</p>
              {m.a && (
                <div className="max-w-[94%] bg-sunken px-4 py-3 text-[15px] text-ink sm:max-w-[90%] sm:text-[14.5px]">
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
      {/* Phones: the question field stays at the bottom of the screen, above the keyboard and the home indicator. */}
      <form
        className="sticky z-10 -mx-6 flex gap-2 border-t border-line bg-bg px-6 pb-[calc(0.75rem+env(safe-area-inset-bottom))] pt-3 md:static md:mx-0 md:border-0 md:bg-transparent md:p-0"
        style={{ bottom: keyboard }}
        onSubmit={(e) => {
          e.preventDefault();
          ask(q);
        }}
      >
        <input
          className="field h-11 min-w-0"
          placeholder="Sualınızı yazın…"
          aria-label="Sual"
          enterKeyHint="send"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          maxLength={500}
        />
        <Button variant="primary" className="h-11 shrink-0 px-5 sm:px-6" disabled={busy || q.trim().length < 2}>
          Göndər
        </Button>
      </form>
    </div>
  );
}
