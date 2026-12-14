import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ExternalLink, Loader2, SendHorizonal, Square } from "lucide-react";
import { api, streamAsk, type AskSource } from "../lib/api";
import { ErrorBanner } from "../components/shared";

interface Turn {
  role: "user" | "assistant";
  content: string;
  sources?: AskSource[];
}

export default function AskPage() {
  const [sourceType, setSourceType] = useState<"url" | "jobs" | "collection">("jobs");
  const [url, setUrl] = useState("");
  const [selectedJobIds, setSelectedJobIds] = useState<string[]>([]);
  const [collectionId, setCollectionId] = useState<string>("");
  const [jobs, setJobs] = useState<any[]>([]);
  const [collections, setCollections] = useState<any[]>([]);
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<Turn[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [llmReady, setLlmReady] = useState<boolean | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.get("/settings").then((s) => setLlmReady(!!s.llm_configured)).catch(() => {});
    api
      .get("/jobs")
      .then((rows) => {
        const done = rows.filter((j: any) => j.status === "completed" && j.completed_urls > 0);
        setJobs(done);
        if (done.length > 0) setSelectedJobIds([done[0].id]);
      })
      .catch(() => {});
    api.get("/collections").then(setCollections).catch(() => {});
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [history, loading]);

  const toggleJob = (id: string) => {
    setSelectedJobIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const stop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setLoading(false);
  };

  const send = async () => {
    const q = question.trim();
    if (!q || loading) return;
    setError(null);
    setQuestion("");

    const priorHistory = history.map(({ role, content }) => ({ role, content }));
    const nextHistory: Turn[] = [...history, { role: "user", content: q }, { role: "assistant", content: "", sources: [] }];
    setHistory(nextHistory);
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;

    const payload: Record<string, unknown> = {
      question: q,
      history: priorHistory,
    };
    if (sourceType === "url") payload.url = url.trim() || undefined;
    else if (sourceType === "jobs") payload.job_ids = selectedJobIds;
    else if (sourceType === "collection" && collectionId) payload.collection_id = Number(collectionId);

    try {
      await streamAsk(
        payload,
        (ev) => {
          if (ev.type === "sources" && ev.sources) {
            setHistory((prev) => {
              const copy = [...prev];
              const last = copy[copy.length - 1];
              if (last?.role === "assistant") copy[copy.length - 1] = { ...last, sources: ev.sources };
              return copy;
            });
          } else if (ev.type === "delta" && ev.content) {
            setHistory((prev) => {
              const copy = [...prev];
              const last = copy[copy.length - 1];
              if (last?.role === "assistant") {
                copy[copy.length - 1] = { ...last, content: last.content + ev.content };
              }
              return copy;
            });
          } else if (ev.type === "error" && ev.message) {
            setError(ev.message);
          }
        },
        controller.signal
      );
    } catch (e: any) {
      if (e.name !== "AbortError") {
        setError(e.message);
        setHistory(history);
        setQuestion(q);
      }
    } finally {
      abortRef.current = null;
      setLoading(false);
    }
  };

  const hasSource =
    (sourceType === "url" && !!url.trim()) ||
    (sourceType === "jobs" && selectedJobIds.length > 0) ||
    (sourceType === "collection" && !!collectionId);

  return (
    <div className="space-y-4">
      <header>
        <h1 className="page-title">Ask</h1>
        <p className="text-sm text-zinc-500">
          Streaming Q&A with relevance chunking and inline citations over URLs, multiple jobs, or an entire collection.
        </p>
      </header>

      {llmReady === false && (
        <div className="rounded-lg border border-yellow-900 bg-yellow-950/40 px-3 py-2 text-sm text-yellow-300">
          No LLM provider configured — set one up in <a href="#/settings" className="underline">Settings</a> to use Ask.
        </div>
      )}

      <div className="card p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex gap-1">
            <button className={`tab text-xs ${sourceType === "jobs" ? "tab-active" : ""}`} onClick={() => setSourceType("jobs")}>
              Jobs ({selectedJobIds.length})
            </button>
            <button className={`tab text-xs ${sourceType === "collection" ? "tab-active" : ""}`} onClick={() => setSourceType("collection")}>
              Collection
            </button>
            <button className={`tab text-xs ${sourceType === "url" ? "tab-active" : ""}`} onClick={() => setSourceType("url")}>
              Single URL
            </button>
          </div>
          {history.length > 0 && (
            <button className="btn-ghost text-xs" onClick={() => setHistory([])}>
              Clear chat
            </button>
          )}
        </div>

        {sourceType === "url" && (
          <div>
            <label className="label">Page URL</label>
            <input className="input" placeholder="https://example.com/article" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
        )}

        {sourceType === "collection" && (
          <div>
            <label className="label">Collection</label>
            <select className="input" value={collectionId} onChange={(e) => setCollectionId(e.target.value)}>
              <option value="">Select a collection…</option>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.job_count} jobs)
                </option>
              ))}
            </select>
          </div>
        )}

        {sourceType === "jobs" && (
          <div>
            <label className="label">Select one or more completed jobs</label>
            {jobs.length === 0 ? (
              <p className="text-xs text-zinc-500">No completed crawl jobs yet.</p>
            ) : (
              <div className="max-h-36 overflow-y-auto rounded-lg border border-surface-border divide-y divide-surface-border/60">
                {jobs.slice(0, 30).map((j) => {
                  const checked = selectedJobIds.includes(j.id);
                  const target = j.payload?.url ?? j.payload?.start_url ?? `${j.completed_urls} pages`;
                  return (
                    <label
                      key={j.id}
                      className="flex items-center gap-2.5 px-3 py-1.5 text-xs hover:bg-surface-overlay/50 cursor-pointer"
                    >
                      <input type="checkbox" checked={checked} onChange={() => toggleJob(j.id)} />
                      <span className="font-mono text-accent">{j.id}</span>
                      <span className="uppercase text-[10px] text-zinc-400">{j.type}</span>
                      <span className="truncate text-zinc-300 flex-1">{target}</span>
                      <span className="text-zinc-500 shrink-0">{j.completed_urls}p</span>
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="card p-4 min-h-[300px] max-h-[540px] overflow-auto space-y-4">
        {history.length === 0 && (
          <p className="text-sm text-zinc-500">
            Ask anything about the selected content — answers stream live with clickable source citations.
          </p>
        )}
        {history.map((t, i) => (
          <div key={i} className={`flex flex-col ${t.role === "user" ? "items-end" : "items-start"}`}>
            <div
              className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm ${
                t.role === "user" ? "bg-accent/20 text-zinc-100" : "bg-surface-overlay text-zinc-200"
              }`}
            >
              {t.role === "assistant" ? (
                <div className="markdown-body">
                  {t.content ? (
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{t.content}</ReactMarkdown>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 text-zinc-400">
                      <Loader2 size={13} className="animate-spin" /> Streaming…
                    </span>
                  )}
                </div>
              ) : (
                t.content
              )}
            </div>
            {t.role === "assistant" && t.sources && t.sources.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5 max-w-[85%]">
                {t.sources.map((src) =>
                  src.job_id ? (
                    <Link
                      key={src.num}
                      to={`/jobs/${src.job_id}?result=${src.index}`}
                      className="inline-flex items-center gap-1 rounded-md border border-surface-border bg-zinc-900/80 px-2 py-1 text-[11px] text-zinc-300 hover:border-accent hover:text-accent"
                      title={src.snippet}
                    >
                      <span className="font-mono font-semibold text-accent">[{src.num}]</span>
                      <span className="max-w-[200px] truncate">{src.title || src.url}</span>
                      <ExternalLink size={10} />
                    </Link>
                  ) : (
                    <a
                      key={src.num}
                      href={src.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-md border border-surface-border bg-zinc-900/80 px-2 py-1 text-[11px] text-zinc-300 hover:border-accent hover:text-accent"
                      title={src.snippet}
                    >
                      <span className="font-mono font-semibold text-accent">[{src.num}]</span>
                      <span className="max-w-[200px] truncate">{src.title || src.url}</span>
                      <ExternalLink size={10} />
                    </a>
                  )
                )}
              </div>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      <ErrorBanner message={error} />

      <div className="flex gap-2">
        <input
          className="input"
          placeholder="Ask a question across your crawled pages…"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && send()}
          disabled={llmReady === false}
        />
        {loading ? (
          <button className="btn-secondary shrink-0 text-red-300" onClick={stop}>
            <Square size={14} /> Stop
          </button>
        ) : (
          <button
            className="btn-primary shrink-0"
            onClick={send}
            disabled={!question.trim() || llmReady === false || !hasSource}
          >
            <SendHorizonal size={16} />
          </button>
        )}
      </div>
    </div>
  );
}
