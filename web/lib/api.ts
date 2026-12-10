// Same origin in production (FastAPI serves this app). In development set NEXT_PUBLIC_API_BASE,
// e.g. http://127.0.0.1:8765, and start the API with ENERGY360_DEV_CORS=1.
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

let currentUser = "u_engineer";
export function setApiUser(id: string) {
  currentUser = id;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

/** The request never reached the server (offline, server down): one Azerbaijani message instead of the browser's
 *  "Failed to fetch" / "Load failed". TopBar shows its connection line when the store holds this message. */
export const NETWORK_ERROR = "bağlantı yoxdur və ya server cavab vermir";

async function send(url: string, init: RequestInit) {
  try {
    return await fetch(url, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(0, "network", NETWORK_ERROR);
  }
}

/** The proxy answers 502/504 (HTML, not our JSON) for the few seconds the app restarts: a deploy or an OS update.
 *  Reads retry through that window (0.5 + 1 + 2 + 4 s) so a restart passes unnoticed. Writes are never retried. */
async function read(url: string, init: RequestInit) {
  for (let i = 0; ; i++) {
    const res = await send(url, init);
    const blink = (res.status === 502 || res.status === 503 || res.status === 504) && !(res.headers.get("content-type") ?? "").includes("json");
    if (!blink || i === 4) return res;
    await new Promise((r) => setTimeout(r, 500 * 2 ** i));
  }
}

async function handle<T>(res: Response): Promise<T> {
  if (res.ok) return (await res.json()) as T;
  let code = "error";
  let message = `Sorğu alınmadı (${res.status})`;
  try {
    const body = await res.json();
    const d = body?.detail;
    if (typeof d === "string") message = d;
    else if (d) {
      code = d.code ?? code;
      message = d.message ?? d.code ?? message;
    }
  } catch {
    /* not json */
  }
  throw new ApiError(res.status, code, message);
}

export async function get<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await read(API_BASE + path, { ...init, headers: { "X-User-Id": currentUser, ...(init?.headers ?? {}) } });
  return handle<T>(res);
}

export async function post<T>(path: string, body?: unknown): Promise<T> {
  const isForm = body instanceof FormData;
  const res = await send(API_BASE + path, {
    method: "POST",
    headers: { "X-User-Id": currentUser, ...(isForm ? {} : { "Content-Type": "application/json" }) },
    body: isForm ? body : JSON.stringify(body ?? {}),
  });
  return handle<T>(res);
}

export async function put<T>(path: string, body: unknown): Promise<T> {
  const res = await send(API_BASE + path, {
    method: "PUT",
    headers: { "X-User-Id": currentUser, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handle<T>(res);
}

export async function del<T>(path: string): Promise<T> {
  const res = await send(API_BASE + path, { method: "DELETE", headers: { "X-User-Id": currentUser } });
  return handle<T>(res);
}

export function fileUrl(path: string) {
  return API_BASE + path;
}

export async function download(path: string, filename: string) {
  const res = await read(API_BASE + path, { headers: { "X-User-Id": currentUser } });
  if (!res.ok) return handle(res);
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
