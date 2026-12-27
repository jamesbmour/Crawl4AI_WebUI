import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, ChevronDown, Download, Folder, GitBranch, RotateCw, Table2, Tag } from "lucide-react";
import { api, download, isTerminalJobStatus, streamJob, type SlimResult } from "../lib/api";
import { CrawlProgress } from "../components/CrawlProgress";
import { JsonBlock } from "../components/JsonBlock";
import { LinkGraph } from "../components/LinkGraph";
import { loadResultTabs, ResultPreview } from "../components/ResultPreview";
import { ErrorBanner, ResultsTable, StatusBadge } from "../components/shared";
import { useJobCancellation } from "../components/useJob";

const RERUN_ENDPOINTS: Record<string, string> = {
  scrape: "/crawl",
  batch: "/crawl/batch",
  deep: "/crawl/deep",
  adaptive: "/adaptive",
};

const EXPORTS = [
  ["zip", "ZIP archive", "Results and every artifact"],
  ["md", "Markdown", "All pages in one file"],
  ["jsonl", "JSON Lines", "One page per line"],
  ["csv", "CSV", "Page index for spreadsheets"],
];

export default function JobDetailPage() {
  const { jobId = "" } = useParams();
  const navigate = useNavigate();
  const [job, setJob] = useState<any>(null);
  const [results, setResults] = useState<SlimResult[]>([]);
  const [searchParams] = useSearchParams();
  // `?result=N` deep-links to one page (used by Search and the Changes tab).
  const [selected, setSelected] = useState<number | null>(() => {
    const index = Number(searchParams.get("result") ?? NaN);
    return Number.isInteger(index) ? index : null;
  });
  const [error, setError] = useState<string | null>(null);
  const [unique, setUnique] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [viewMode, setViewMode] = useState<"table" | "graph">("table");
  const [collections, setCollections] = useState<any[]>([]);
  const [tagDraft, setTagDraft] = useState("");
  const cancellation = useJobCancellation(jobId, !!job?.running && !isTerminalJobStatus(job.status));

  useEffect(() => {
    api.get("/collections").then(setCollections).catch(() => {});
    loadResultTabs().catch(() => {});
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let unsubscribe: (() => void) | undefined;
    const refresh = async () => {
      const jobPath = `/jobs/${jobId}`;
      const [snapshot, pages] = await Promise.all([
        api.get(jobPath, signal),
        api.get(`${jobPath}/results`, signal),
      ]);
      // A job can finish between the parallel reads.
      const currentPages = !snapshot.running && pages.length < snapshot.completed_urls
        ? await api.get(`${jobPath}/results`, signal)
        : pages;
      if (!signal.aborted) {
        setJob(snapshot);
        setResults(currentPages);
      }
      return snapshot;
    };
    const reportError = (error: Error) => {
      if (!signal.aborted) setError(error.message);
    };
    refresh().then((snapshot) => {
      if (!signal.aborted && snapshot.running) {
        unsubscribe = streamJob(jobId, ({ type, status, result, message }) => {
          if (type === "result" && result) {
            setResults((prev) => {
              const exists = prev.some((r) => r.index === result.index);
              return exists ? prev : [...prev, result];
            });
          }
          if (type === "status" && isTerminalJobStatus(status)) refresh().catch(reportError);
          if (type === "error" && message) setError(message);
        });
      }
    }).catch(reportError);
    return () => {
      controller.abort();
      unsubscribe?.();
    };
  }, [jobId]);

  useEffect(() => {
    // Auto-open single-result jobs
    if (results.length === 1 && selected === null) setSelected(results[0].index);
  }, [results, selected]);

  if (!job) return error ? <ErrorBanner message={error} /> : <p className="text-sm text-zinc-400" role="status">Loading job…</p>;

  const showDepth = job.type === "deep" || job.type === "adaptive";
  const showProgress = job.type === "batch" || job.type === "deep";
  const failedUrls = showProgress ? [...new Set(results.filter((r) => !r.success && r.url).map((r) => r.url))] : [];

  const updateMeta = async (patch: { collection_id?: number | null; tags?: string[] }) => {
    try {
      const updated = await api.patch(`/jobs/${job.id}/meta`, patch);
      setJob(updated);
    } catch (e: any) {
      setError(e.message);
    }
  };

  const addTag = () => {
    const clean = tagDraft.trim().replace(/^#/, "");
    if (!clean) return;
    const next = [...new Set([...(job.tags ?? []), clean])];
    setTagDraft("");
    updateMeta({ tags: next });
  };

  const removeTag = (t: string) => {
    updateMeta({ tags: (job.tags ?? []).filter((x: string) => x !== t) });
  };

  const launch = async (path: string, payload: unknown) => {
    setRerunning(true);
    setError(null);
    try {
      const { job_id } = await api.post(path, payload);
      navigate(`/jobs/${job_id}`);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setRerunning(false);
    }
  };

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center gap-3">
        <Link to="/jobs" className="btn-ghost !p-2" aria-label="Back to jobs">
          <ArrowLeft size={16} />
        </Link>
        <div className="min-w-0 flex-1">
          <h1 className="page-title font-mono">{job.id}</h1>
          <p className="text-sm text-zinc-500 capitalize">
            {job.type} · {new Date(job.created_at * 1000).toLocaleString()}
          </p>
        </div>
        {!showProgress && <StatusBadge status={job.status} />}
        {RERUN_ENDPOINTS[job.type] && !job.running && (
          <button
            className="btn-secondary !py-1.5 text-xs"
            disabled={rerunning}
            onClick={() => launch(RERUN_ENDPOINTS[job.type], job.payload)}
          >
            <RotateCw size={14} /> Re-run
          </button>
        )}
        {failedUrls.length > 0 && !job.running && (
          <button
            className="btn-secondary !py-1.5 text-xs"
            disabled={rerunning}
            title="Start a batch crawl of only the failed URLs with the same settings"
            onClick={() => launch("/crawl/batch", {
              urls: failedUrls,
              config: job.payload.config ?? {},
              dispatcher: job.payload.dispatcher,
            })}
          >
            <RotateCw size={14} /> Retry {failedUrls.length} failed
          </button>
        )}
        {!!results.length && <Link className="btn-secondary text-xs" to={`/insights?job=${job.id}`}>Crawl insights</Link>}
        <details className="relative">
          <summary className="btn-secondary cursor-pointer list-none !py-1.5 text-xs [&::-webkit-details-marker]:hidden">
            <Download size={14} aria-hidden="true" /> Export <ChevronDown size={13} aria-hidden="true" />
          </summary>
          <div className="card absolute right-0 z-10 mt-1 w-60 p-1 shadow-xl shadow-black/40">
            {results.length > 1 && <label className="block px-3 py-2 text-xs">
              <input type="checkbox" checked={unique} onChange={e => setUnique(e.target.checked)}/> Exclude duplicate pages
            </label>}
            {EXPORTS.map(([format, label, hint]) => (
              <a
                key={format}
                className="block rounded-md px-3 py-2 hover:bg-surface-overlay"
                href={`/api/jobs/${job.id}/export.${format}${unique ? "?unique=true" : ""}`}
                onClick={(event) => event.currentTarget.closest("details")?.removeAttribute("open")}
              >
                <span className="block text-sm text-zinc-100">{label}</span>
                <span className="block text-xs text-zinc-400">{hint}</span>
              </a>
            ))}
          </div>
        </details>
      </header>

      <ErrorBanner message={error ?? job.error} />

      {job.extra?.exported_records != null && <button className="btn-secondary" onClick={() =>
        download(`/jobs/${job.id}/artifacts/0/workflow.jsonl`, `workflow-${job.id}.jsonl`).catch(e => setError(e.message))}>
        <Download size={15} /> Workflow export · {job.extra.exported_records} records
      </button>}

      {/* Collection & Tags bar */}
      <div className="card px-4 py-2.5 flex flex-wrap items-center gap-3 text-xs">
        <div className="flex items-center gap-1.5">
          <Folder size={13} className="text-zinc-400" />
          <select
            className="input !h-8 !py-1 !w-auto text-xs"
            aria-label="Job collection"
            value={job.collection_id ?? ""}
            onChange={(e) => updateMeta({ collection_id: e.target.value ? Number(e.target.value) : null })}
          >
            <option value="">No collection</option>
            {collections.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Tag size={13} className="text-zinc-400" />
          {(job.tags ?? []).map((t: string) => (
            <span key={t} className="inline-flex items-center gap-1 rounded-full bg-accent/15 px-2 py-0.5 text-accent">
              #{t}
              <button type="button" className="hover:text-white" aria-label={`Remove tag ${t}`} onClick={() => removeTag(t)}>×</button>
            </span>
          ))}
          <input
            className="input !h-8 !py-1 w-28 text-xs"
            placeholder="Add tag…"
            value={tagDraft}
            onChange={(e) => setTagDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addTag();
              }
            }}
          />
        </div>
      </div>

      {showProgress && (
        <CrawlProgress
          kind={job.type}
          jobId={jobId}
          status={job.status}
          results={results}
          total={job.total_urls}
          stopping={cancellation.stopping}
          cancelError={cancellation.cancelError}
          onCancel={job.running ? cancellation.cancel : undefined}
          showJobLink={false}
        />
      )}

      {job.extra?.confidence !== undefined && (
        <div className="card p-4 text-sm text-zinc-300">
          Adaptive stats — confidence:{" "}
          {typeof job.extra.confidence === "number" ? `${(job.extra.confidence * 100).toFixed(0)}%` : "n/a"} · pages
          crawled: {job.extra.pages_crawled}
        </div>
      )}

      {results.length > 1 && (
        <div className="space-y-2">
          <div className="flex items-center gap-1">
            <button type="button" className={`tab text-xs ${viewMode === "table" ? "tab-active" : ""}`} onClick={() => setViewMode("table")}>
              <Table2 size={13} className="inline mr-1" /> Results table ({results.length})
            </button>
            <button type="button" className={`tab text-xs ${viewMode === "graph" ? "tab-active" : ""}`} onClick={() => setViewMode("graph")}>
              <GitBranch size={13} className="inline mr-1" /> Link graph & site tree
            </button>
          </div>
          {viewMode === "table" ? (
            <ResultsTable results={results} onSelect={(r) => setSelected(r.index)} selected={selected} showDepth={showDepth} />
          ) : (
            <LinkGraph jobId={jobId} selected={selected} onSelect={setSelected} />
          )}
        </div>
      )}

      {selected !== null && <ResultPreview jobId={jobId} index={selected} />}

      <details className="card p-4">
        <summary className="text-sm font-semibold text-zinc-300 cursor-pointer">Request payload</summary>
        <JsonBlock data={job.payload} />
      </details>
    </div>
  );
}
