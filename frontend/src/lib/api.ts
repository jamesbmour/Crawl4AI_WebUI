export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function handle(res: Response) {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json();
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...(extra ?? {}) };
  const key = typeof window !== "undefined" ? localStorage.getItem("c4ai:api_key") : null;
  if (key) headers["X-API-Key"] = key;
  return headers;
}

export const api = {
  get: (path: string, signal?: AbortSignal) =>
    fetch(`/api${path}`, { signal, headers: authHeaders() }).then(handle),
  post: (path: string, body?: unknown, signal?: AbortSignal) =>
    fetch(`/api${path}`, {
      signal,
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: body === undefined ? undefined : JSON.stringify(body),
    }).then(handle),
  put: (path: string, body: unknown) =>
    fetch(`/api${path}`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    }).then(handle),
  patch: (path: string, body: unknown) =>
    fetch(`/api${path}`, {
      method: "PATCH",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    }).then(handle),
  delete: (path: string) => fetch(`/api${path}`, { method: "DELETE", headers: authHeaders() }).then(handle),
};

export interface AskSource {
  num: number;
  job_id: string | null;
  index: number;
  url: string;
  title: string;
  snippet: string;
}

export interface AskStreamEvent {
  type: "sources" | "delta" | "done" | "error";
  source?: string;
  sources?: AskSource[];
  content?: string;
  message?: string;
}

export async function streamAsk(
  body: Record<string, unknown>,
  onEvent: (event: AskStreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch("/api/ask/stream", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) {
    await handle(res);
    return;
  }
  const reader = res.body?.getReader();
  if (!reader) return;
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data: "));
      if (!line) continue;
      try {
        onEvent(JSON.parse(line.slice(6)) as AskStreamEvent);
      } catch {
        /* ignore malformed frame */
      }
    }
  }
}

export interface JobEvent {
  type: "status" | "progress" | "result" | "adaptive_stats" | "error";
  status?: string;
  message?: string;
  error?: string;
  result?: SlimResult;
  completed?: number;
  total?: number;
  stats?: Record<string, unknown>;
}

export interface SlimResult {
  index: number;
  url: string;
  success: boolean;
  status_code?: number | null;
  error_message?: string | null;
  depth?: number | null;
  score?: number | null;
  markdown_length?: number;
  artifacts?: string[];
}

export function isTerminalJobStatus(status?: string) {
  return status === "paused" || status === "completed" || status === "failed" || status === "cancelled";
}

/** Subscribe to a job's SSE stream. Returns an unsubscribe function. */
export function streamJob(jobId: string, onEvent: (e: JobEvent) => void): () => void {
  const es = new EventSource(`/api/jobs/${jobId}/stream`);
  es.onmessage = (msg) => {
    try {
      const event = JSON.parse(msg.data) as JobEvent;
      onEvent(event);
      if (event.type === "error" || (event.type === "status" && isTerminalJobStatus(event.status))) {
        es.close();
      }
    } catch {
      /* keepalive / malformed */
    }
  };
  es.onerror = () => {
    // EventSource retries automatically; close after terminal handled above.
  };
  return () => es.close();
}

export function artifactUrl(jobId: string, index: number, name: string, download = false) {
  return `/api/jobs/${jobId}/artifacts/${index}/${name}${download ? "?download=1" : ""}`;
}

/** Recursively drop null / undefined / '' / empty arrays & objects from a payload. */
export function prune<T>(value: T): T | undefined {
  if (value === null || value === undefined) return undefined;
  if (typeof value === "string") return (value.trim() === "" ? undefined : value) as T | undefined;
  if (Array.isArray(value)) {
    const arr = value.map((v) => prune(v)).filter((v) => v !== undefined);
    return (arr.length ? arr : undefined) as T | undefined;
  }
  if (typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      const p = prune(v);
      if (p !== undefined) out[k] = p;
    }
    return (Object.keys(out).length ? out : undefined) as T | undefined;
  }
  return value;
}

export async function fetchBlob(path: string, body?: unknown): Promise<Blob> {
  const res = await fetch(`/api${path}`, {
    method: body ? "POST" : "GET",
    headers: authHeaders(body ? { "Content-Type": "application/json" } : {}),
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) await handle(res);
  return res.blob();
}

export async function download(path: string, name: string, body?: unknown) {
  const anchor = document.createElement("a");
  anchor.href = URL.createObjectURL(await fetchBlob(path, body));
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(anchor.href), 30000);
}
