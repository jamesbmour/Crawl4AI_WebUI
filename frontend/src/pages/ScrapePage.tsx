import { useRef, useState, type FormEvent } from "react";
import { ArrowUpRight, FileText, Globe, Loader2, Play, SlidersHorizontal } from "lucide-react";
import { Link } from "react-router-dom";
import { prune } from "../lib/api";
import { CRAWL4AI_DOCS_URL } from "../lib/config";
import { ConfigPanel } from "../components/ConfigPanel";
import { CodeSnippetButton } from "../components/CodeSnippetModal";
import { ResultPreview } from "../components/ResultPreview";
import { ErrorBanner, JobBar } from "../components/shared";
import { useCrawlSettings } from "../components/useCrawlSettings";
import { useJob } from "../components/useJob";

export default function ScrapePage() {
  const [mode, setMode] = useState("");
  const [limit, setLimit] = useState(5);
  const [selector, setSelector] = useState("");
  const [delay, setDelay] = useState(1200);
  const [url, setUrl] = useState(CRAWL4AI_DOCS_URL);
  const { settings, ready } = useCrawlSettings();
  const [startError, setStartError] = useState<string | null>(null);
  const settingsRef = useRef<HTMLElement>(null);
  const job = useJob();
  const running = job.status === "running" || job.status === "queued";
  const canRun = ready && !running && !!url.trim();

  const run = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!canRun) return;
    setStartError(null);
    try {
      await job.start("/crawl", { url: url.trim(), config: prune(settings.config) ?? {},
        pagination: mode ? {mode, limit, selector: selector.trim(), wait_ms: delay} : undefined });
    } catch (error) {
      setStartError((error as Error).message);
    }
  };

  return (
    <div className="space-y-5 sm:space-y-7">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="page-title">Scrape</h1>
          <p className="text-sm">Turn a single page into markdown, structured data, or a screenshot.</p>
        </div>
        <div className="flex items-center gap-2">
          <CodeSnippetButton input={{ mode: "scrape", url: url.trim(), config: settings.config }} />
          <Link className="btn-secondary" to="/jobs">
            Job history <ArrowUpRight size={15} aria-hidden="true" />
          </Link>
        </div>
      </header>

      <div className="crawl-workspace">
        <section className="crawl-request card min-w-0 p-4 sm:p-5" aria-label="Crawl request">
          <form onSubmit={run}>
            <label className="label" htmlFor="scrape-url">Page URL</label>
            <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto]">
              <div className="relative min-w-0">
                <Globe size={17} className="pointer-events-none absolute left-3 top-3.5 text-zinc-400" aria-hidden="true" />
                <input
                  className="input h-11 pl-10 font-mono text-base"
                  id="scrape-url"
                  aria-describedby="scrape-url-help"
                  inputMode="url"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  placeholder="https://example.com"
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                />
              </div>
              <button type="submit" className="btn-primary h-11 whitespace-nowrap" disabled={!canRun}>
                {running ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
                {running ? "Crawling…" : "Run scrape"}
              </button>
            </div>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-x-2">
              <p className="py-2 text-xs text-zinc-400" id="scrape-url-help">
                Supports web URLs, <code>raw:</code> and <code>file://</code>.
              </p>
              <button type="button" className="btn-ghost !px-2 text-xs xl:hidden" onClick={() => settingsRef.current?.focus()}>
                <SlidersHorizontal size={14} aria-hidden="true" /> Crawl settings
              </button>
            </div>
            <div className="space-y-2 border-t border-surface-border pt-3">
              <label className="label">Automatic pagination
                <select className="input mt-1" value={mode} onChange={e => {setMode(e.target.value);setSelector("");}}>
                  <option value="">Off · single page</option>
                  <option value="links">Next links and numbered pages</option>
                  <option value="button">JavaScript Next button</option>
                  <option value="more">Load more button</option>
                  <option value="scroll">Infinite scroll</option>
                </select>
              </label>
              {mode && <>
                <div className="flex gap-2">
                  <label className="label flex-1">Max pages including first<input className="input" type="number" min={2} max={50} required value={limit} onChange={e => setLimit(+e.target.value)}/></label>
                  {mode !== "links" && <label className="label flex-1">Wait per step (ms)<input className="input" type="number" min={100} max={10000} required value={delay} onChange={e => setDelay(+e.target.value)}/></label>}
                </div>
                {mode !== "scroll" && <input aria-label="Pagination selector" className="input" value={selector} placeholder="Optional CSS selector" onChange={e => setSelector(e.target.value)}/>}
                <p className="text-xs text-zinc-400">{mode === "links" ? "Each same-origin page is saved separately." : mode === "button" ? "Saves a result after each Next click that changes the page text." : "Captures one expanded page after loading stops."}</p>
              </>}
            </div>
          </form>
          <div className="space-y-2 empty:hidden">
            <ErrorBanner message={startError ?? job.error} />
            <JobBar job={job} onCancel={job.cancel} />
          </div>
        </section>

        <section className="crawl-output min-w-0 space-y-2" aria-labelledby="scrape-output-title">
          <h2 id="scrape-output-title" className="text-base font-semibold text-zinc-100">Output</h2>
          {job.jobId && job.results.length > 1 && <Link className="btn-secondary" to={`/jobs/${job.jobId}`}>View all {job.results.length} pages</Link>}
          {job.jobId && job.results.length > 0 ? (
            <ResultPreview jobId={job.jobId} index={0} />
          ) : (
            <div className="card flex min-h-48 flex-col items-center justify-center gap-3 p-5 text-center sm:min-h-60">
              <span className="grid h-10 w-10 place-items-center rounded-lg bg-surface-overlay text-accent">
                <FileText size={20} aria-hidden="true" />
              </span>
              <p className="text-sm text-zinc-400" role="status">
                {running ? "Waiting for the page result…" : job.status === "idle" ? "Run a scrape to preview the result." : "This crawl returned no preview."}
              </p>
            </div>
          )}
        </section>

        <section ref={settingsRef} tabIndex={-1} className="crawl-options min-w-0 scroll-mt-4" aria-label="Crawl settings">
          <ConfigPanel mode="scrape" />
        </section>
      </div>
    </div>
  );
}
