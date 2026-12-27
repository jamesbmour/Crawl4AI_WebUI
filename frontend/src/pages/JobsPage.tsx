import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Download, Folder, FolderPlus, RefreshCw, Trash2, XCircle } from "lucide-react";
import { api } from "../lib/api";
import { StatusBadge } from "../components/shared";

export default function JobsPage() {
  const [jobs, setJobs] = useState<any[]>([]);
  const [collections, setCollections] = useState<any[]>([]);
  const [tags, setTags] = useState<{ tag: string; count: number }[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [type, setType] = useState("");
  const [collectionFilter, setCollectionFilter] = useState<string>("");
  const [tagFilter, setTagFilter] = useState<string>("");
  const [checked, setChecked] = useState<Set<string>>(new Set());

  const refresh = async () => {
    setLoading(true);
    try {
      const [jRows, cRows, tRows] = await Promise.all([
        api.get("/jobs"),
        api.get("/collections"),
        api.get("/tags"),
      ]);
      setJobs(jRows);
      setCollections(cRows);
      setTags(tRows);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, []);

  const fmtDuration = (j: any) => {
    if (!j.started_at) return "—";
    const end = j.finished_at ?? Date.now() / 1000;
    const s = Math.max(0, end - j.started_at);
    return s < 60 ? `${s.toFixed(1)}s` : `${Math.floor(s / 60)}m ${(s % 60).toFixed(0)}s`;
  };

  const label = (j: any) => {
    const p = j.payload ?? {};
    return p.url ?? p.start_url ?? (Array.isArray(p.urls) ? `${p.urls.length} URLs` : "");
  };

  const collectionMap = new Map(collections.map((c) => [c.id, c]));

  const needle = query.trim().toLowerCase();
  const shown = jobs.filter((j) => {
    const p = j.payload ?? {};
    const text = [j.id, p.url, p.start_url, p.query, ...(j.tags ?? []), ...(Array.isArray(p.urls) ? p.urls : [])]
      .join(" ")
      .toLowerCase();
    const matchCol = !collectionFilter || String(j.collection_id ?? "") === collectionFilter;
    const matchTag = !tagFilter || (j.tags ?? []).includes(tagFilter);
    return (!status || j.status === status) && (!type || j.type === type) && matchCol && matchTag && text.includes(needle);
  });
  const selected = shown.filter((j) => checked.has(j.id));

  const toggle = (ids: string[], on: boolean) => {
    const next = new Set(checked);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    setChecked(next);
  };

  const deleteSelected = async () => {
    if (!window.confirm(`Delete ${selected.length} ${selected.length === 1 ? "job" : "jobs"} and their artifacts?`)) return;
    await Promise.allSettled(selected.map((j) => api.delete(`/jobs/${j.id}`)));
    setChecked(new Set());
    refresh();
  };

  const assignSelectedToCollection = async (cid: string) => {
    const value = cid ? Number(cid) : null;
    await Promise.allSettled(selected.map((j) => api.patch(`/jobs/${j.id}/meta`, { collection_id: value })));
    setChecked(new Set());
    refresh();
  };

  const createCollection = async () => {
    const name = window.prompt("New collection name:");
    if (!name?.trim()) return;
    await api.post("/collections", { name: name.trim() });
    refresh();
  };

  const activeCollection = collectionFilter ? collectionMap.get(Number(collectionFilter)) : null;

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="page-title">Jobs</h1>
          <p className="text-sm text-zinc-500">Every crawl run, with stored results, collections, tags, and artifacts.</p>
        </div>
        <div className="flex items-center gap-2">
          <button className="btn-secondary !py-1.5 text-xs" onClick={createCollection}>
            <FolderPlus size={14} /> New collection
          </button>
          <button className="btn-secondary !py-1.5 text-xs" onClick={refresh} disabled={loading}>
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
        </div>
      </header>

      {/* Collections strip */}
      {collections.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            className={`rounded-full border px-3 py-1 text-xs ${!collectionFilter ? "border-accent bg-accent/15 text-accent" : "border-surface-border text-zinc-400 hover:text-zinc-200"}`}
            onClick={() => setCollectionFilter("")}
          >
            All jobs ({jobs.length})
          </button>
          {collections.map((c) => {
            const active = collectionFilter === String(c.id);
            return (
              <button
                key={c.id}
                type="button"
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs ${
                  active ? "border-accent bg-accent/15 text-accent" : "border-surface-border text-zinc-300 hover:border-zinc-600"
                }`}
                onClick={() => setCollectionFilter(active ? "" : String(c.id))}
              >
                <Folder size={12} />
                {c.name} ({c.job_count})
              </button>
            );
          })}
          {activeCollection && (
            <div className="ml-auto flex items-center gap-1.5">
              <a
                className="btn-ghost !py-1 !px-2 text-xs"
                href={`/api/collections/${activeCollection.id}/export.md`}
              >
                <Download size={12} /> Export MD
              </a>
              <a
                className="btn-ghost !py-1 !px-2 text-xs"
                href={`/api/collections/${activeCollection.id}/export.jsonl`}
              >
                <Download size={12} /> JSONL
              </a>
              <button
                type="button"
                className="btn-ghost !py-1 !px-2 text-xs text-red-400"
                onClick={async () => {
                  if (window.confirm(`Delete collection "${activeCollection.name}"? Jobs inside will remain.`)) {
                    await api.delete(`/collections/${activeCollection.id}`);
                    setCollectionFilter("");
                    refresh();
                  }
                }}
              >
                <Trash2 size={12} /> Delete collection
              </button>
            </div>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          className="input max-w-xs"
          aria-label="Filter jobs by URL or ID"
          placeholder="Filter by URL, tag, or job ID…"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <select className="input !w-auto" aria-label="Filter by status" value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">All statuses</option>
          {["queued", "running", "paused", "completed", "failed", "cancelled"].map((s) => <option key={s}>{s}</option>)}
        </select>
        <select className="input !w-auto" aria-label="Filter by type" value={type} onChange={(event) => setType(event.target.value)}>
          <option value="">All types</option>
          {[...new Set(jobs.map((j) => j.type))].map((t) => <option key={t}>{t}</option>)}
        </select>
        {tags.length > 0 && (
          <select className="input !w-auto" aria-label="Filter by tag" value={tagFilter} onChange={(e) => setTagFilter(e.target.value)}>
            <option value="">All tags</option>
            {tags.map((t) => (
              <option key={t.tag} value={t.tag}>#{t.tag} ({t.count})</option>
            ))}
          </select>
        )}
        {shown.length !== jobs.length && (
          <span role="status" className="text-xs text-zinc-400">{shown.length} of {jobs.length} jobs</span>
        )}
        {selected.length > 0 && (
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {collections.length > 0 && (
              <select
                className="input !w-auto text-xs"
                aria-label="Assign selected jobs to collection"
                defaultValue=""
                onChange={(e) => {
                  if (e.target.value !== "__noop") {
                    assignSelectedToCollection(e.target.value);
                    e.target.value = "__noop";
                  }
                }}
              >
                <option value="__noop">Move {selected.length} to collection…</option>
                <option value="">(Remove from collection)</option>
                {collections.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            )}
            <button className="btn-secondary text-xs text-red-300 border-red-900/70 hover:border-red-700 hover:bg-red-950/40" onClick={deleteSelected}>
              <Trash2 size={14} aria-hidden="true" /> Delete {selected.length} selected
            </button>
          </div>
        )}
      </div>

      <div className="card table-scroll" role="region" aria-label="Job history" tabIndex={0}>
        <table className="min-w-[760px] w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-zinc-500 border-b border-surface-border">
              <th className="px-3 py-2 w-8">
                <input
                  type="checkbox"
                  className="accent-orange-500"
                  aria-label="Select all listed jobs"
                  checked={shown.length > 0 && selected.length === shown.length}
                  onChange={(event) => toggle(shown.map((j) => j.id), event.target.checked)}
                />
              </th>
              <th className="px-3 py-2">Job</th>
              <th className="px-3 py-2">Type</th>
              <th className="px-3 py-2">Target & Tags</th>
              <th className="px-3 py-2">Pages</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Duration</th>
              <th className="px-3 py-2 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((j) => {
              const col = j.collection_id ? collectionMap.get(j.collection_id) : null;
              return (
                <tr key={j.id} className="border-b border-surface-border/50 hover:bg-surface-overlay/40">
                  <td className="px-3 py-2">
                    <input
                      type="checkbox"
                      className="accent-orange-500"
                      aria-label={`Select job ${j.id}`}
                      checked={checked.has(j.id)}
                      onChange={(event) => toggle([j.id], event.target.checked)}
                    />
                  </td>
                  <td className="px-3 py-2">
                    <Link to={`/jobs/${j.id}`} className="font-mono text-xs text-accent hover:underline">
                      {j.id}
                    </Link>
                  </td>
                  <td className="px-3 py-2 text-zinc-300 capitalize">{j.type}</td>
                  <td className="px-3 py-2 text-zinc-400 max-w-[300px]">
                    <div className="truncate" title={label(j)}>{label(j)}</div>
                    {(col || (j.tags && j.tags.length > 0)) && (
                      <div className="mt-1 flex flex-wrap items-center gap-1">
                        {col && (
                          <span className="inline-flex items-center gap-1 rounded bg-surface-overlay px-1.5 py-0.5 text-[10px] text-zinc-300">
                            <Folder size={10} /> {col.name}
                          </span>
                        )}
                        {(j.tags ?? []).map((t: string) => (
                          <span key={t} className="rounded bg-accent/15 px-1.5 py-0.5 text-[10px] text-accent">#{t}</span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 text-zinc-400">
                    {j.completed_urls}
                    {j.total_urls ? `/${j.total_urls}` : ""}
                  </td>
                  <td className="px-3 py-2">
                    <StatusBadge status={j.status} />
                  </td>
                  <td className="px-3 py-2 text-zinc-500 text-xs">{fmtDuration(j)}</td>
                  <td className="px-3 py-2">
                    <div className="flex justify-end gap-1">
                      {j.running && (
                        <button
                          className="btn-ghost !p-1.5 text-yellow-400"
                          title="Cancel"
                          onClick={async () => {
                            await api.post(`/jobs/${j.id}/cancel`).catch(() => {});
                            refresh();
                          }}
                        >
                          <XCircle size={14} />
                        </button>
                      )}
                      <a className="btn-ghost !p-1.5" title="Export zip" href={`/api/jobs/${j.id}/export.zip`}>
                        <Download size={14} />
                      </a>
                      <button
                        className="btn-ghost !p-1.5 text-red-400"
                        title="Delete"
                        onClick={async () => {
                          if (window.confirm(`Delete job ${j.id} and its artifacts?`)) {
                            await api.delete(`/jobs/${j.id}`);
                            refresh();
                          }
                        }}
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
            {shown.length === 0 && !loading && (
              <tr>
                <td colSpan={8} className="px-3 py-8 text-center text-sm text-zinc-500">
                  {jobs.length ? "No jobs match these filters." : "No jobs yet — run a crawl from any page."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
