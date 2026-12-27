import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle, Clock, History, Loader2, Pause, Play, Plus, RefreshCw, Trash2, Zap,
} from "lucide-react";
import { api } from "../lib/api";
import { ErrorBanner, StatusBadge } from "../components/shared";

interface Schedule {
  id: number;
  name: string;
  job_type: "scrape" | "batch" | "deep";
  payload: Record<string, any>;
  interval_minutes: number | null;
  cron_expr: string | null;
  enabled: boolean;
  collection_id: number | null;
  tags: string[];
  last_run_at: number | null;
  next_run_at: number | null;
  last_job_id: string | null;
  last_status: string | null;
  last_changed: boolean;
  run_count: number;
}

const INTERVAL_PRESETS = [
  { label: "Every 15 min", minutes: 15 },
  { label: "Hourly", minutes: 60 },
  { label: "Every 6 hours", minutes: 360 },
  { label: "Daily", minutes: 1440 },
  { label: "Weekly", minutes: 10080 },
];

export default function SchedulesPage() {
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [collections, setCollections] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  // New schedule form state
  const [name, setName] = useState("");
  const [jobType, setJobType] = useState<"scrape" | "batch" | "deep" | "workflow">("scrape");
  const [schemas, setSchemas] = useState<any[]>([]);
  const [schemaId, setSchemaId] = useState("");
  const [rule, setRule] = useState("");
  const [value, setValue] = useState("");
  const [pattern, setPattern] = useState("*");
  const [contains, setContains] = useState("");
  const workflow = jobType === "workflow";
  const [target, setTarget] = useState("");
  const [mode, setMode] = useState<"interval" | "cron">("interval");
  const [intervalMinutes, setIntervalMinutes] = useState(60);
  const [cronExpr, setCronExpr] = useState("0 * * * *");
  const [collectionId, setCollectionId] = useState<string>("");
  const [tagsText, setTagsText] = useState("");
  const [maxDepth, setMaxDepth] = useState(2);
  const [maxPages, setMaxPages] = useState(25);
  const [submitting, setSubmitting] = useState(false);

  // Expanded run history
  const [runsFor, setRunsFor] = useState<number | null>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [runningId, setRunningId] = useState<number | null>(null);

  const refresh = async () => {
    setLoading(true);
    try {
      const [list, cols] = await Promise.all([api.get("/schedules"), api.get("/collections")]);
      setSchedules(list);
      setCollections(cols);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
    api.get("/schemas").then(rows => setSchemas(rows.filter((s: any) => ["css", "xpath"].includes(s.kind)))).catch(e => setError(e.message));
  }, []);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !target.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const schema = schemas.find(s => String(s.id) === schemaId);
      const payload = workflow
        ? { urls: [], workflow: { domain: target.trim(), pattern, contains, limit: maxPages } }
        : jobType === "batch"
          ? { urls: target.split(/\s+/).map((u) => u.trim()).filter(Boolean) }
          : jobType === "deep"
            ? { url: target.trim(), strategy: "bfs", max_depth: maxDepth, max_pages: maxPages }
            : { url: target.trim() };
      const tags = tagsText.split(",").map((t) => t.trim()).filter(Boolean);
      await api.post("/schedules", {
        name: name.trim(),
        job_type: workflow ? "batch" : jobType,
        payload: {
          ...payload,
          config: { capture: { cache_mode: "bypass" },
            extraction: schema ? { type: schema.kind, schema_id: schema.id } : undefined },
          alert: rule ? { kind: rule, value } : undefined,
        },
        interval_minutes: mode === "interval" ? intervalMinutes : null,
        cron_expr: mode === "cron" ? cronExpr.trim() : null,
        enabled: true,
        collection_id: collectionId ? Number(collectionId) : null,
        tags,
      });
      setName("");
      setRule(""); setValue(""); setSchemaId(""); setContains(""); setPattern("*");
      setTarget("");
      setTagsText("");
      setCreating(false);
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSubmitting(false);
    }
  };

  const toggle = async (id: number) => {
    setError(null);
    try {
      await api.post(`/schedules/${id}/toggle`);
      await refresh();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const runNow = async (id: number) => {
    setRunningId(id);
    setError(null);
    try {
      await api.post(`/schedules/${id}/run`);
      await refresh();
      if (runsFor === id) setRuns(await api.get(`/schedules/${id}/runs`));
    } catch (e: any) {
      setError(e.message);
    } finally {
      setRunningId(null);
    }
  };

  const openRuns = async (id: number) => {
    if (runsFor === id) {
      setRunsFor(null);
      return;
    }
    setRunsFor(id);
    setRuns(await api.get(`/schedules/${id}/runs`).catch(() => []));
  };

  const remove = async (id: number) => {
    if (!window.confirm("Delete this schedule? Past crawl jobs will remain in history.")) return;
    await api.delete(`/schedules/${id}`);
    if (runsFor === id) setRunsFor(null);
    await refresh();
  };

  const formatTarget = (s: Schedule) => {
    if (s.job_type === "batch") {
      const urls = s.payload?.urls ?? [];
      return `${urls.length} URL${urls.length === 1 ? "" : "s"}`;
    }
    return s.payload?.url ?? "";
  };

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="page-title">Monitors & Schedules</h1>
          <p className="text-sm text-zinc-500">
            Run recurring crawls on an interval or cron schedule with automatic content change detection.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" className="btn-secondary !py-1.5 text-xs" onClick={refresh} disabled={loading}>
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
          <button type="button" className="btn-primary !py-1.5 text-xs" onClick={() => setCreating(!creating)}>
            <Plus size={14} /> New monitor
          </button>
        </div>
      </header>

      <ErrorBanner message={error} />

      {creating && (
        <form onSubmit={create} className="card p-5 space-y-4">
          <h2 className="text-sm font-semibold text-zinc-100">Create recurring monitor</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="label">Monitor name</label>
              <input
                className="input"
                placeholder="Pricing page watch"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </div>
            <div>
              <label className="label">Crawl mode</label>
              <select
                className="input"
                value={jobType}
                onChange={(e) => setJobType(e.target.value as typeof jobType)}
              >
                <option value="scrape">Single page scrape</option>
                <option value="batch">Batch crawl (multiple URLs)</option>
                <option value="workflow">Workflow · sitemap to JSON Lines</option>
                <option value="deep">Deep crawl (recursive)</option>
              </select>
            </div>
          </div>

          <div>
            <label className="label">{jobType === "batch" ? "URLs (one per line)" : workflow ? "Sitemap domain" : "Target URL"}</label>
            {jobType === "batch" ? (
              <textarea
                className="input min-h-[84px] font-mono text-xs"
                placeholder={"https://example.com/pricing\nhttps://example.com/changelog"}
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                required
              />
            ) : (
              <input
                className="input font-mono"
                placeholder={workflow ? "example.com" : "https://example.com/pricing"}
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                required
              />
            )}
          </div>

          {workflow && <div className="space-y-3">
            <p className="text-sm text-accent">Discover URLs → Crawl → Extract → Filter records → Export JSONL</p>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="label">URL pattern<input required className="input" value={pattern} onChange={e => setPattern(e.target.value)} /></label>
              <label className="label">Page limit<input required className="input" type="number" min={1} max={500} value={maxPages} onChange={e => setMaxPages(+e.target.value)} /></label>
              <label className="label">Record contains<input className="input" placeholder="Any text" value={contains} onChange={e => setContains(e.target.value)} /></label>
            </div>
          </div>}
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="label">Extraction schema
              <select className="input" value={schemaId} onChange={e => setSchemaId(e.target.value)} required={workflow || ["price", "field"].includes(rule)}>
                <option value="">No schema</option>
                {schemas.map(s => <option value={s.id} key={s.id}>{s.name}</option>)}
              </select>
            </label>
            <label className="label">Smart alert
              <select className="input" value={rule} onChange={e => {setRule(e.target.value); setValue(e.target.value === "stock" ? "In stock" : "");}}>
                <option value="">Off</option><option value="price">Price drops</option>
                <option value="field">Field changes</option><option value="keyword">Keyword appears</option>
                <option value="stock">Availability text appears</option>
              </select>
            </label>
            {rule && <label className="label">{["price", "field"].includes(rule) ? "Exact field name" : "Text to match"}
              <input className="input" required value={value} onChange={e => setValue(e.target.value)} />
            </label>}
          </div>
          <p className="text-xs text-zinc-400">Save CSS or XPath schemas in <Link className="text-accent" to="/extraction">Extraction</Link>.
            {rule && <> Subscribe a webhook to rule.matched in <Link className="text-accent" to="/settings">Settings</Link>. First run sets the baseline.</>}
          </p>
          {jobType === "deep" && (
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="label">Max depth</label>
                <input type="number" min={1} max={10} className="input" value={maxDepth} onChange={(e) => setMaxDepth(Number(e.target.value))} />
              </div>
              <div>
                <label className="label">Max pages</label>
                <input type="number" min={1} max={500} className="input" value={maxPages} onChange={(e) => setMaxPages(Number(e.target.value))} />
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <button type="button" className={`tab text-xs ${mode === "interval" ? "tab-active" : ""}`} onClick={() => setMode("interval")}>
                  Interval
                </button>
                <button type="button" className={`tab text-xs ${mode === "cron" ? "tab-active" : ""}`} onClick={() => setMode("cron")}>
                  Cron (UTC)
                </button>
              </div>
              {mode === "interval" ? (
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-1.5">
                    {INTERVAL_PRESETS.map((p) => (
                      <button
                        key={p.minutes}
                        type="button"
                        className={`rounded-md border px-2 py-1 text-xs ${
                          intervalMinutes === p.minutes
                            ? "border-accent bg-accent/15 text-accent"
                            : "border-surface-border text-zinc-400 hover:text-zinc-200"
                        }`}
                        onClick={() => setIntervalMinutes(p.minutes)}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                  <input
                    type="number"
                    min={1}
                    className="input"
                    value={intervalMinutes}
                    onChange={(e) => setIntervalMinutes(Number(e.target.value))}
                  />
                </div>
              ) : (
                <div>
                  <input
                    className="input font-mono"
                    placeholder="0 9 * * 1-5"
                    value={cronExpr}
                    onChange={(e) => setCronExpr(e.target.value)}
                  />
                  <p className="mt-1 text-xs text-zinc-500">5-field UTC cron: min hour dom month dow (e.g. `*/30 * * * *`).</p>
                </div>
              )}
            </div>

            <div className="space-y-3">
              <div>
                <label className="label">Collection (optional)</label>
                <select className="input" value={collectionId} onChange={(e) => setCollectionId(e.target.value)}>
                  <option value="">None</option>
                  {collections.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">Tags (comma-separated)</label>
                <input className="input" placeholder="monitor, pricing" value={tagsText} onChange={(e) => setTagsText(e.target.value)} />
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 pt-1">
            <button type="submit" className="btn-primary" disabled={submitting}>
              {submitting ? <Loader2 size={14} className="animate-spin" /> : <Clock size={14} />}
              Create monitor
            </button>
            <button type="button" className="btn-ghost" onClick={() => setCreating(false)}>Cancel</button>
          </div>
        </form>
      )}

      {schedules.length === 0 && !loading ? (
        <div className="card p-8 text-center space-y-2">
          <Clock size={24} className="mx-auto text-zinc-500" />
          <p className="text-sm text-zinc-300">No recurring monitors yet.</p>
          <p className="text-xs text-zinc-500">Create a monitor to automatically re-crawl pages and detect content changes.</p>
        </div>
      ) : (
        <div className="space-y-3">
          {schedules.map((s) => (
            <div key={s.id} className="card p-4 space-y-3">
              <div className="flex flex-wrap items-start gap-3">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-zinc-100">{s.name}</span>
                    <span className="rounded bg-surface-overlay px-2 py-0.5 text-[11px] uppercase text-zinc-300">{s.job_type}</span>
                    <span className={`rounded-full px-2 py-0.5 text-[11px] ${s.enabled ? "bg-green-950 text-green-400" : "bg-zinc-800 text-zinc-400"}`}>
                      {s.enabled ? "Active" : "Paused"}
                    </span>
                    {s.last_changed && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-950/70 px-2 py-0.5 text-[11px] text-amber-300">
                        <AlertTriangle size={11} /> Changed on last run
                      </span>
                    )}
                    {s.tags?.map((t) => (
                      <span key={t} className="rounded bg-accent/15 px-1.5 py-0.5 text-[11px] text-accent">#{t}</span>
                    ))}
                  </div>
                  <p className="font-mono text-xs text-zinc-400 break-all">{s.payload.workflow ? `Workflow · ${s.payload.workflow.domain} · ${s.payload.workflow.pattern}` : formatTarget(s)}
                    {s.payload.alert && ` · Alert on ${s.payload.alert.kind} · ${s.payload.alert.value}`}</p>
                  <p className="text-xs text-zinc-500">
                    Cadence: <span className="text-zinc-300 font-mono">{s.cron_expr ? `cron(${s.cron_expr})` : `every ${s.interval_minutes}m`}</span>
                    {" · "}Runs: <span className="text-zinc-300">{s.run_count}</span>
                    {s.next_run_at && (
                      <> · Next: <span className="text-zinc-300">{new Date(s.next_run_at * 1000).toLocaleString()}</span></>
                    )}
                    {s.last_job_id && (
                      <>
                        {" · "}Last:{" "}
                        <Link to={`/jobs/${s.last_job_id}`} className="font-mono text-accent hover:underline">
                          {s.last_job_id}
                        </Link>
                      </>
                    )}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    className="btn-secondary !py-1.5 text-xs"
                    disabled={runningId === s.id}
                    onClick={() => runNow(s.id)}
                  >
                    {runningId === s.id ? <Loader2 size={13} className="animate-spin" /> : <Zap size={13} />}
                    Run now
                  </button>
                  <button type="button" className="btn-ghost !py-1.5 text-xs" onClick={() => toggle(s.id)}>
                    {s.enabled ? <><Pause size={13} /> Pause</> : <><Play size={13} /> Resume</>}
                  </button>
                  <button type="button" className="btn-ghost !py-1.5 text-xs" onClick={() => openRuns(s.id)}>
                    <History size={13} /> History
                  </button>
                  <button type="button" className="btn-ghost !p-1.5 text-red-400" aria-label={`Delete ${s.name}`} onClick={() => remove(s.id)}>
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>

              {runsFor === s.id && (
                <div className="border-t border-surface-border pt-3 space-y-1.5">
                  <p className="text-xs font-semibold text-zinc-400">Recent scheduled runs</p>
                  {runs.length === 0 ? (
                    <p className="text-xs text-zinc-500">No runs recorded yet.</p>
                  ) : (
                    runs.map((j) => (
                      <div key={j.id} className="flex items-center gap-3 text-xs rounded-md bg-surface-overlay/50 px-3 py-1.5">
                        <Link to={`/jobs/${j.id}`} className="font-mono text-accent hover:underline">{j.id}</Link>
                        <StatusBadge status={j.status} />
                        <span className="text-zinc-400">{j.completed_urls} pages</span>
                        <span className="ml-auto text-zinc-500">{new Date(j.created_at * 1000).toLocaleString()}</span>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
