import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { ask, report } from "../api";
import { cn } from "../lib/cn";
import type { ChatMessage } from "../types";
import { buttonClass } from "./ui";

const SUGGESTED = [
  "Bu israfın ən böyük üç səbəbi nədir?",
  "Qeyri-iş günləri ilə bağlı nə tapdın?",
  "Gələn il bunun təkrarlanmaması üçün nə etməliyik?",
];

/**
 * Questions about this run, answered from the run's own numbers. Set as a
 * transcript: the question in small capitals, the answer as plain text, the
 * tools it read listed underneath.
 */
export function Ask({ runId, focus, llm }: { runId: string; focus: string | null; llm: boolean }) {
  const [msgs, setMsgs] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMsgs([]);
  }, [runId]);
  useEffect(() => {
    if (msgs.length) end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [msgs, busy]);

  async function send(text: string) {
    if (!text.trim() || busy) return;
    const next: ChatMessage[] = [...msgs, { role: "user", content: text.trim() }];
    setMsgs(next);
    setInput("");
    setBusy(true);
    try {
      const r = await ask(runId, next);
      setMsgs([...next, { role: "assistant", content: r.text, tools: r.tools, mode: r.mode }]);
    } catch (e) {
      setMsgs([...next, { role: "assistant", content: `Cavab alınmadı: ${(e as Error).message}` }]);
    } finally {
      setBusy(false);
    }
  }

  async function doReport() {
    if (busy) return;
    const next: ChatMessage[] = [...msgs, { role: "user", content: "Enerji meneceri üçün hesabat" }];
    setMsgs(next);
    setBusy(true);
    try {
      const r = await report(runId);
      setMsgs([...next, { role: "assistant", content: r.text, tools: r.tools, mode: r.mode }]);
    } finally {
      setBusy(false);
    }
  }

  const prompts = focus ? [`${focus} niyə israfdır və nə etməliyik?`, ...SUGGESTED] : SUGGESTED;

  return (
    <div className="grid gap-x-14 gap-y-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,8fr)]">
      <div>
        <p className="m-0 mb-5 max-w-[46ch] leading-relaxed text-dim">
          Cavablar yalnız bu təhlilin rəqəmlərindən qurulur. Sayğac faylının özü heç yerə göndərilmir.
          {llm ? " Cavabları Claude yazır." : " Dil modeli qoşulmayıb; cavablar hazır şablonlardan yığılır."}
        </p>
        <ul className="m-0 list-none p-0">
          {prompts.map((q) => (
            <li key={q} className="border-b border-line">
              <button type="button" disabled={busy} onClick={() => send(q)} className="w-full cursor-pointer py-2.5 text-left text-[13.5px] text-dim transition-colors hover:text-text disabled:opacity-50">
                {q}
              </button>
            </li>
          ))}
          <li className="border-b border-line">
            <button type="button" disabled={busy} onClick={doReport} className="w-full cursor-pointer py-2.5 text-left text-[13.5px] text-dim transition-colors hover:text-text disabled:opacity-50">
              Enerji meneceri üçün hesabat yaz
            </button>
          </li>
        </ul>
      </div>

      <div className="min-w-0">
        <div className="max-h-[560px] overflow-y-auto pr-2">
          {msgs.length === 0 && <div className="border border-dashed border-line px-5 py-8 text-dim">Sual soldakı siyahıdan seçilə və ya aşağıda yazıla bilər.</div>}
          {msgs.map((m, i) =>
            m.role === "user" ? (
              <div key={i} className={cn("label text-text", i > 0 && "mt-8 border-t border-line pt-6")}>
                {m.content}
              </div>
            ) : (
              <div key={i} className="mt-3">
                <div className="prose-answer max-w-[72ch] leading-relaxed">
                  <Markdown>{m.content}</Markdown>
                </div>
                <div className="num mt-2 text-[11px] text-faint">
                  {m.mode === "llm" ? "Claude" : "şablon"}
                  {m.tools && m.tools.length > 0 && `, oxunan: ${m.tools.map((t) => t.name).join(", ")}`}
                </div>
              </div>
            ),
          )}
          {busy && <div className="mt-3 text-dim">Cavab hazırlanır…</div>}
          <div ref={end} />
        </div>
        <form
          className="mt-6 flex border border-line-strong focus-within:border-text"
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Məsələn: iyulda nə baş verib?"
            className="min-w-0 flex-1 bg-transparent px-4 py-3 text-[14px] text-text outline-none placeholder:text-faint"
          />
          <button className={buttonClass("ghost", "h-auto border-l border-line")} disabled={busy || !input.trim()}>
            Soruş
          </button>
        </form>
      </div>
    </div>
  );
}
