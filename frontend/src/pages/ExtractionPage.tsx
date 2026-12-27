import { useEffect, useState } from "react";
import { Loader2, Play, Save, Sparkles, Trash2, Zap } from "lucide-react";
import { api, prune } from "../lib/api";
import { VisualBuilder } from "../components/VisualBuilder";
import { ExtractionEditor } from "../components/ExtractionEditor";
import { useCrawlSettings } from "../components/useCrawlSettings";
import { ErrorBanner, JobBar } from "../components/shared";
import { JsonBlock } from "../components/JsonBlock";
import { useJob } from "../components/useJob";

type SourceMode = "url" | "stored" | "html";

export default function ExtractionPage() {
  const [sourceMode, setSourceMode] = useState<SourceMode>("url");
  const [testUrl, setTestUrl] = useState("");
  const [rawHtml, setRawHtml] = useState("");
  const [sources, setSources] = useState<any[]>([]);
  const [selectedSource, setSelectedSource] = useState("");

  const [extraction, setExtraction] = useState<Record<string, any>>({ type: "css" });
  const [extracted, setExtracted] = useState<any>(null);
  const [testStats, setTestStats] = useState<{ elapsed_ms: number; match_count: number; html_length: number; source: string } | null>(null);
  const [instantRunning, setInstantRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { settings: { config: crawlConfig }, ready: configReady } = useCrawlSettings();
  const job = useJob();

  // Schema generation
  const [genQuery, setGenQuery] = useState("");
  const [genLoading, setGenLoading] = useState(false);
  const [genError, setGenError] = useState<string | null>(null);

  // Library
  const [schemas, setSchemas] = useState<any[]>([]);
  const refreshSchemas = () => api.get("/schemas").then(setSchemas).catch(() => {});
  useEffect(() => {
    refreshSchemas();
    api.get("/extraction/sources").then((rows) => {
      setSources(rows);
      if (rows.length > 0) setSelectedSource(`${rows[0].job_id}:${rows[0].index}`);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (job.jobId && job.results.length > 0 && job.status !== "running") {
      api
        .get(`/jobs/${job.jobId}/results/0`)
        .then((r) => setExtracted(r.extracted_content ?? { note: "No extracted content — check your selectors." }))
        .catch(() => {});
    }
  }, [job.status, job.results, job.jobId]);

  const testLiveUrl = async () => {
    if (!configReady || !testUrl.trim()) return;
    setError(null);
    setExtracted(null);
    setTestStats(null);
    const config = { ...crawlConfig, extraction };
    try {
      await job.start("/crawl", { url: testUrl.trim(), config: prune(config) ?? {} });
    } catch (e: any) {
      setError(e.message);
    }
  };

  const testInstant = async () => {
    setError(null);
    setExtracted(null);
    setTestStats(null);
    setInstantRunning(true);
    try {
      const payload: Record<string, any> = { extraction };
      if (sourceMode === "stored") {
        const [jid, idx] = selectedSource.split(":");
        payload.job_id = jid;
        payload.result_index = Number(idx || 0);
      } else if (sourceMode === "html") {
        payload.html = rawHtml;
      } else {
        payload.url = testUrl.trim();
      }
      const res = await api.post("/extraction/test", payload);
      setExtracted(res.data);
      setTestStats({
        elapsed_ms: res.elapsed_ms,
        match_count: res.match_count,
        html_length: res.html_length,
        source: res.source,
      });
    } catch (e: any) {
      setError(e.message);
    } finally {
      setInstantRunning(false);
    }
  };

  const generate = async () => {
    if (!testUrl.trim() && !(sourceMode === "html" && rawHtml.trim())) return;
    setGenLoading(true);
    setGenError(null);
    try {
      const res = await api.post("/schema/generate", {
        url: sourceMode === "url" ? testUrl.trim() : undefined,
        html: sourceMode === "html" ? rawHtml : undefined,
        query: genQuery || undefined,
        schema_type: extraction.type === "xpath" ? "XPATH" : "CSS",
      });
      setExtraction({ ...extraction, schema: res.schema, schema_id: undefined });
    } catch (e: any) {
      setGenError(e.message);
    } finally {
      setGenLoading(false);
    }
  };

  const saveToLibrary = async () => {
    const name = window.prompt("Schema name:");
    if (!name) return;
    const kind = extraction.type === "none" ? "css" : extraction.type;
    const payload =
      kind === "regex"
        ? { regex_builtin: extraction.regex_builtin, regex_custom: extraction.regex_custom }
        : kind === "llm"
          ? extraction.llm_schema ?? {}
          : extraction.schema ?? {};
    await api.post("/schemas", { name, kind, payload });
    refreshSchemas();
  };

  const running = job.status === "running" || job.status === "queued";
  const supportsInstant = extraction.type === "css" || extraction.type === "xpath" || extraction.type === "regex";
  const canInstant =
    supportsInstant &&
    !instantRunning &&
    ((sourceMode === "stored" && !!selectedSource) ||
      (sourceMode === "html" && !!rawHtml.trim()) ||
      (sourceMode === "url" && !!testUrl.trim()));

  return (
    <div className="space-y-4">
      <header>
        <h1 className="page-title">Extraction studio</h1>
        <p className="text-sm text-zinc-500">
          Build and instantaneously test CSS, XPath, Regex, or LLM extraction schemas against live URLs, stored pages, or raw HTML.
        </p>
      </header>

      <div className="card p-4 space-y-3">
        <div className="flex flex-wrap items-center gap-1">
          <button type="button" className={`tab text-xs ${sourceMode === "url" ? "tab-active" : ""}`} onClick={() => setSourceMode("url")}>
            Live URL
          </button>
          <button type="button" className={`tab text-xs ${sourceMode === "stored" ? "tab-active" : ""}`} onClick={() => setSourceMode("stored")}>
            Stored page HTML ({sources.length})
          </button>
          <button type="button" className={`tab text-xs ${sourceMode === "html" ? "tab-active" : ""}`} onClick={() => setSourceMode("html")}>
            Paste raw HTML
          </button>
        </div>

        {sourceMode === "url" && (
          <div className="flex flex-wrap gap-2">
            <input
              className="input flex-1 text-base"
              placeholder="https://news.ycombinator.com"
              value={testUrl}
              onChange={(e) => setTestUrl(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && !running && testLiveUrl()}
            />
            <button className="btn-primary shrink-0" onClick={testLiveUrl} disabled={!configReady || running || !testUrl.trim()}>
              {running ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
              Full crawl test
            </button>
            {supportsInstant && (
              <button className="btn-secondary shrink-0" onClick={testInstant} disabled={!canInstant}>
                {instantRunning ? <Loader2 size={15} className="animate-spin" /> : <Zap size={15} />}
                Quick test
              </button>
            )}
          </div>
        )}

        {sourceMode === "stored" && (
          <div className="flex flex-wrap gap-2">
            <select
              className="input flex-1 font-mono text-xs"
              value={selectedSource}
              onChange={(e) => setSelectedSource(e.target.value)}
            >
              {sources.length === 0 && <option value="">No stored pages yet — run a scrape first</option>}
              {sources.map((s) => (
                <option key={`${s.job_id}:${s.index}`} value={`${s.job_id}:${s.index}`}>
                  [{s.job_id} #{s.index}] {s.url}
                </option>
              ))}
            </select>
            <button className="btn-primary shrink-0" onClick={testInstant} disabled={!canInstant}>
              {instantRunning ? <Loader2 size={15} className="animate-spin" /> : <Zap size={15} />}
              Instant test (no browser)
            </button>
          </div>
        )}

        {sourceMode === "html" && (
          <div className="space-y-2">
            <textarea
              className="input min-h-[110px] font-mono text-xs"
              placeholder="<div class='item'><h2>Title</h2><span class='price'>$19</span></div>"
              value={rawHtml}
              onChange={(e) => setRawHtml(e.target.value)}
            />
            <button className="btn-primary" onClick={testInstant} disabled={!canInstant}>
              {instantRunning ? <Loader2 size={15} className="animate-spin" /> : <Zap size={15} />}
              Instant test
            </button>
          </div>
        )}
        <VisualBuilder key={sourceMode + (sourceMode === "stored" ? selectedSource : sourceMode === "url" ? testUrl : rawHtml)}
          source={sourceMode === "stored" ? {job_id:selectedSource.split(":")[0],result_index:Number(selectedSource.split(":")[1])}
            : sourceMode === "url" ? {url:testUrl.trim()} : {html:rawHtml}}
          apply={schema => setExtraction({type:"css",schema})}/>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
        <div className="space-y-4">
          <div className="card p-4">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-semibold text-zinc-200">Strategy</h3>
              <button className="btn-ghost !px-2 !py-1 text-xs" onClick={saveToLibrary}>
                <Save size={14} /> Save to library
              </button>
            </div>
            <ExtractionEditor value={extraction} onChange={setExtraction} />
          </div>

          {(extraction.type === "css" || extraction.type === "xpath") && (
            <div className="card p-4 space-y-2">
              <h3 className="text-sm font-semibold text-zinc-200 flex items-center gap-2">
                <Sparkles size={15} className="text-accent" /> Generate schema with LLM
              </h3>
              <p className="text-xs text-zinc-500">
                One-time LLM call analyzes the page or pasted HTML and produces a reusable schema — extraction itself stays LLM-free.
              </p>
              <input
                className="input"
                placeholder="What to extract, e.g. 'posts with title, points, comment count'"
                value={genQuery}
                onChange={(e) => setGenQuery(e.target.value)}
              />
              <button
                className="btn-secondary"
                onClick={generate}
                disabled={genLoading || (sourceMode === "html" ? !rawHtml.trim() : !testUrl.trim())}
              >
                {genLoading ? <Loader2 size={15} className="animate-spin" /> : <Sparkles size={15} />}
                Generate schema
              </button>
              <ErrorBanner message={genError} />
            </div>
          )}

          <div className="card p-4">
            <h3 className="text-sm font-semibold text-zinc-200 mb-2">Schema library</h3>
            {schemas.length === 0 && <p className="text-xs text-zinc-500">Saved schemas appear here for reuse across pages.</p>}
            <div className="space-y-1.5">
              {schemas.map((s) => (
                <div key={s.id} className="flex items-center gap-2 text-sm rounded-lg border border-surface-border px-3 py-2">
                  <span className="text-[10px] uppercase font-semibold text-accent bg-accent/10 rounded px-1.5 py-0.5">{s.kind}</span>
                  <span className="text-zinc-200">{s.name}</span>
                  <div className="ml-auto flex gap-1">
                    <button
                      className="btn-ghost !px-2 !py-1 text-xs"
                      onClick={() =>
                        setExtraction(
                          s.kind === "regex"
                            ? { type: "regex", ...s.payload }
                            : { type: s.kind, schema: s.payload, schema_id: undefined }
                        )
                      }
                    >
                      Load
                    </button>
                    <button
                      className="btn-ghost !px-2 !py-1 text-xs text-red-400"
                      onClick={async () => {
                        await api.delete(`/schemas/${s.id}`);
                        refreshSchemas();
                      }}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="space-y-3">
          <ErrorBanner message={error ?? job.error} />
          <JobBar job={job} onCancel={job.cancel} />
          <div className="card p-4 min-h-[300px] space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-zinc-200">Extracted data</h3>
              {testStats && (
                <span className="text-xs font-mono text-zinc-400">
                  {testStats.match_count} {testStats.match_count === 1 ? "match" : "matches"} · {testStats.elapsed_ms} ms · {(testStats.html_length / 1024).toFixed(1)} KB HTML
                </span>
              )}
            </div>
            {extracted !== null ? (
              <JsonBlock data={extracted} />
            ) : (
              <p className="text-sm text-zinc-500">Run an instant test or full crawl test to see extracted JSON here.</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
