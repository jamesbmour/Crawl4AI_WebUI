import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BarChart3, Database, HardDrive, Loader2, RefreshCw, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { ErrorBanner } from "../components/shared";

function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export default function AnalyticsPage() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Storage cleanup controls
  const [olderThanDays, setOlderThanDays] = useState(30);
  const [artifactsOnly, setArtifactsOnly] = useState(true);
  const [onlyFailed, setOnlyFailed] = useState(false);
  const [vacuum, setVacuum] = useState(true);
  const [cleanupPreview, setCleanupPreview] = useState<any>(null);
  const [cleaning, setCleaning] = useState(false);

  const load = async (windowDays = days) => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.get(`/analytics?days=${windowDays}`));
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(days);
  }, [days]);

  const runCleanup = async (dryRun: boolean) => {
    if (!dryRun && !window.confirm("Proceed with deleting the matched items? This cannot be undone.")) return;
    setCleaning(true);
    setError(null);
    try {
      const res = await api.post("/storage/cleanup", {
        older_than_days: olderThanDays,
        statuses: onlyFailed ? ["failed", "cancelled"] : undefined,
        artifacts_only: artifactsOnly,
        dry_run: dryRun,
        vacuum: !dryRun && vacuum,
      });
      setCleanupPreview(res);
      if (!dryRun) await load(days);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setCleaning(false);
    }
  };

  const daily: any[] = data?.daily ?? [];
  const maxDaily = Math.max(1, ...daily.map((d) => d.jobs));
  const summary = data?.summary;
  const storage = data?.storage;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="page-title">Analytics & Storage</h1>
          <p className="text-sm text-zinc-500">Crawl throughput, success rates, top domains, and disk space management.</p>
        </div>
        <div className="flex items-center gap-2">
          <select className="input !w-auto text-xs" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
          </select>
          <button type="button" className="btn-secondary !py-1.5 text-xs" onClick={() => load(days)} disabled={loading}>
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
        </div>
      </header>

      <ErrorBanner message={error} />

      {!data && loading && (
        <p className="flex items-center gap-2 text-sm text-zinc-400">
          <Loader2 size={15} className="animate-spin" /> Loading analytics…
        </p>
      )}

      {summary && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            <div className="card p-4">
              <p className="text-xs text-zinc-500">Total jobs</p>
              <p className="mt-1 text-2xl font-semibold text-zinc-100">{summary.total_jobs}</p>
            </div>
            <div className="card p-4">
              <p className="text-xs text-zinc-500">Pages crawled</p>
              <p className="mt-1 text-2xl font-semibold text-zinc-100">{summary.total_pages}</p>
            </div>
            <div className="card p-4">
              <p className="text-xs text-zinc-500">Page success rate</p>
              <p className="mt-1 text-2xl font-semibold text-green-400">{summary.success_rate}%</p>
            </div>
            <div className="card p-4">
              <p className="text-xs text-zinc-500">Avg job duration</p>
              <p className="mt-1 text-2xl font-semibold text-zinc-100">{summary.avg_duration_s}s</p>
            </div>
            <div className="card p-4">
              <p className="text-xs text-zinc-500">Storage used</p>
              <p className="mt-1 text-2xl font-semibold text-accent">{fmtBytes(storage.total_bytes)}</p>
            </div>
          </div>

          {/* Daily bar chart */}
          <section className="card p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                <BarChart3 size={15} className="text-accent" /> Daily crawl jobs ({days}d)
              </h2>
              <div className="flex items-center gap-3 text-xs text-zinc-400">
                <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-sm bg-emerald-500" /> Completed</span>
                <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-sm bg-red-500" /> Failed</span>
              </div>
            </div>
            <div className="overflow-x-auto">
              <svg viewBox={`0 0 ${Math.max(400, daily.length * 18)} 150`} className="w-full h-40">
                {daily.map((d, i) => {
                  const totalH = (d.jobs / maxDaily) * 115;
                  const failH = (d.failed / maxDaily) * 115;
                  const okH = Math.max(0, totalH - failH);
                  const x = i * 18 + 4;
                  return (
                    <g key={d.date}>
                      <title>{`${d.date}: ${d.jobs} jobs (${d.completed} ok, ${d.failed} failed) · ${d.pages} pages`}</title>
                      <rect x={x} y={125 - totalH} width={12} height={failH} rx={2} fill="#ef4444" />
                      <rect x={x} y={125 - okH} width={12} height={okH} rx={2} fill="#10b981" />
                      {(i === 0 || i === daily.length - 1 || i % Math.max(1, Math.floor(daily.length / 6)) === 0) && (
                        <text x={x + 6} y={142} textAnchor="middle" fill="#71717a" fontSize="9">
                          {d.date.slice(5)}
                        </text>
                      )}
                    </g>
                  );
                })}
              </svg>
            </div>
          </section>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Top domains */}
            <section className="card p-5 space-y-3">
              <h2 className="text-sm font-semibold text-zinc-100">Top crawled domains</h2>
              {data.top_domains.length === 0 ? (
                <p className="text-xs text-zinc-500">No crawled pages recorded yet.</p>
              ) : (
                <div className="space-y-2">
                  {data.top_domains.map((d: any) => (
                    <div key={d.domain} className="flex items-center gap-3 text-xs">
                      <span className="font-mono text-zinc-200 truncate flex-1">{d.domain}</span>
                      <span className="text-zinc-400">{d.pages} pages</span>
                      <span className={`w-12 text-right font-mono ${d.success_rate >= 90 ? "text-green-400" : d.success_rate >= 60 ? "text-amber-400" : "text-red-400"}`}>
                        {d.success_rate}%
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Storage breakdown & largest jobs */}
            <section className="card p-5 space-y-3">
              <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                <HardDrive size={15} className="text-accent" /> Disk footprint
              </h2>
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div className="rounded-lg bg-surface-overlay/70 p-3">
                  <div className="flex items-center gap-1.5 text-zinc-400"><Database size={13} /> SQLite DB</div>
                  <div className="mt-1 font-mono text-base text-zinc-100">{fmtBytes(storage.db_bytes)}</div>
                </div>
                <div className="rounded-lg bg-surface-overlay/70 p-3">
                  <div className="flex items-center gap-1.5 text-zinc-400"><HardDrive size={13} /> Artifacts folder</div>
                  <div className="mt-1 font-mono text-base text-zinc-100">{fmtBytes(storage.artifacts_bytes)}</div>
                </div>
              </div>
              {storage.largest_jobs.length > 0 && (
                <div className="space-y-1.5 pt-1">
                  <p className="text-xs text-zinc-500">Largest jobs on disk</p>
                  {storage.largest_jobs.slice(0, 6).map((j: any) => (
                    <div key={j.job_id} className="flex items-center justify-between text-xs">
                      <Link to={`/jobs/${j.job_id}`} className="font-mono text-accent hover:underline">{j.job_id}</Link>
                      <span className="font-mono text-zinc-400">{fmtBytes(j.bytes)}</span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          {/* Storage cleanup */}
          <section className="card p-5 space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">Storage retention & cleanup</h2>
              <p className="text-xs text-zinc-500">Preview what will be pruned before deleting old artifacts or jobs.</p>
            </div>
            <div className="flex flex-wrap items-end gap-4">
              <div>
                <label className="label">Older than (days)</label>
                <input
                  type="number"
                  min={0}
                  max={3650}
                  className="input w-28"
                  value={olderThanDays}
                  onChange={(e) => setOlderThanDays(Number(e.target.value))}
                />
              </div>
              <label className="flex items-center gap-2 text-xs text-zinc-300 pb-2">
                <input type="checkbox" checked={artifactsOnly} onChange={(e) => setArtifactsOnly(e.target.checked)} />
                Delete binary artifacts only (keep job rows)
              </label>
              <label className="flex items-center gap-2 text-xs text-zinc-300 pb-2">
                <input type="checkbox" checked={onlyFailed} onChange={(e) => setOnlyFailed(e.target.checked)} />
                Failed & cancelled jobs only
              </label>
              <label className="flex items-center gap-2 text-xs text-zinc-300 pb-2">
                <input type="checkbox" checked={vacuum} onChange={(e) => setVacuum(e.target.checked)} />
                VACUUM SQLite
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className="btn-secondary text-xs" disabled={cleaning} onClick={() => runCleanup(true)}>
                Preview cleanup
              </button>
              <button
                type="button"
                className="btn-secondary text-xs text-red-300 border-red-900/70 hover:border-red-700 hover:bg-red-950/40"
                disabled={cleaning}
                onClick={() => runCleanup(false)}
              >
                <Trash2 size={14} /> Run cleanup
              </button>
            </div>
            {cleanupPreview && (
              <div className="rounded-lg border border-surface-border bg-surface-overlay/50 px-3 py-2 text-xs text-zinc-300">
                {cleanupPreview.dry_run ? "Dry run:" : "Cleaned:"}{" "}
                <strong>{cleanupPreview.matched_jobs}</strong> jobs matched ·{" "}
                <strong>{fmtBytes(cleanupPreview.reclaimed_bytes)}</strong>{" "}
                {cleanupPreview.dry_run ? "would be reclaimed" : "reclaimed"}.
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
