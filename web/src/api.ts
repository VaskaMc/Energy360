import type { ChatMessage, RunResult } from "./types";

async function json<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let msg = `${r.status}`;
    try {
      const b = await r.json();
      msg = b.detail ?? msg;
    } catch {
      /* not json */
    }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export async function analyzeFile(file: File, tariff: number): Promise<RunResult> {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("tariff", String(tariff));
  return json(await fetch("/api/analyze", { method: "POST", body: fd }));
}

export async function analyzeSample(tariff: number): Promise<RunResult> {
  return json(await fetch(`/api/sample?tariff=${tariff}`, { method: "POST" }));
}

export async function health(): Promise<{ llm: boolean; model: string }> {
  return json(await fetch("/api/health"));
}

export interface AskReply {
  text: string;
  tools: { name: string; input: unknown }[];
  mode: "llm" | "offline";
}

export async function ask(runId: string, messages: ChatMessage[]): Promise<AskReply> {
  return json(
    await fetch(`/api/runs/${runId}/ask`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ messages: messages.map(({ role, content }) => ({ role, content })) }),
    }),
  );
}

export async function report(runId: string): Promise<AskReply> {
  return json(await fetch(`/api/runs/${runId}/report`, { method: "POST" }));
}
