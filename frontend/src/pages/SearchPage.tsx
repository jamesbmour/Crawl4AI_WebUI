import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Loader2, Search } from "lucide-react";
import { api } from "../lib/api";
import { ErrorBanner } from "../components/shared";

interface Hit {
  job_id: string;
  index: number;
  url: string | null;
  created_at: number;
  in_content: number;
  snippet: string;
}

const MAX_HITS = 50;

function Highlight({ text, query }: { text: string; query: string }) {
  const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return (
    <>
      {text.split(new RegExp(`(${escaped})`, "ig")).map((part, i) =>
        i % 2 ? <mark key={i} className="rounded bg-accent/25 px-0.5 text-zinc-100">{part}</mark> : part
      )}
    </>
  );
}

export default function SearchPage() {
  // The query lives in the URL so going back from a job restores the results.
  const [params, setParams] = useSearchParams();
  const query = (params.get("q") ?? "").trim();
  const collectionId = params.get("collection_id") ?? "";
  const tag = params.get("tag") ?? "";
  const [draft, setDraft] = useState(query);
  const [collections, setCollections] = useState<any[]>([]);
  const [tags, setTags] = useState<{ tag: string; count: number }[]>([]);
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    api.get("/collections").then(setCollections).catch(() => {});
    api.get("/tags").then(setTags).catch(() => {});
  }, []);

  useEffect(() => {
    setError(null);
    if (query.length < 2) {
      setHits(null);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    const qs = new URLSearchParams({ q: query, limit: String(MAX_HITS) });
    if (collectionId) qs.set("collection_id", collectionId);
    if (tag) qs.set("tag", tag);
    api.get(`/search?${qs.toString()}`, controller.signal)
      .then(setHits)
      .catch((error: Error) => {
        if (!controller.signal.aborted) setError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [query, collectionId, tag]);

  const updateParams = (next: { q?: string; collection_id?: string; tag?: string }) => {
    const merged = { q: query, collection_id: collectionId, tag, ...next };
    const out: Record<string, string> = {};
    if (merged.q.trim()) out.q = merged.q.trim();
    if (merged.collection_id) out.collection_id = merged.collection_id;
    if (merged.tag) out.tag = merged.tag;
    setParams(out);
  };

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    updateParams({ q: draft });
  };

  return (
    <div className="space-y-4">
      <header>
        <h1 className="page-title">Search</h1>
        <p className="text-sm text-zinc-500">Find text in every page you have crawled, across all jobs.</p>
      </header>

      <form onSubmit={submit} className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto]">
        <div className="relative min-w-0">
          <Search size={17} className="pointer-events-none absolute left-3 top-3.5 text-zinc-400" aria-hidden="true" />
          <input
            type="search"
            className="input h-11 pl-10 text-base"
            aria-label="Search crawled pages"
            placeholder="Words from a page or part of a URL"
            autoFocus
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
          />
        </div>
        <button type="submit" className="btn-primary h-11" disabled={loading || draft.trim().length < 2}>
          {loading ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Search size={16} aria-hidden="true" />}
          Search
        </button>
      </form>

      {(collections.length > 0 || tags.length > 0) && (
        <div className="flex flex-wrap items-center gap-2">
          {collections.length > 0 && (
            <select
              className="input !w-auto text-xs"
              aria-label="Filter search by collection"
              value={collectionId}
              onChange={(e) => updateParams({ collection_id: e.target.value })}
            >
              <option value="">All collections</option>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          )}
          {tags.length > 0 && (
            <select
              className="input !w-auto text-xs"
              aria-label="Filter search by tag"
              value={tag}
              onChange={(e) => updateParams({ tag: e.target.value })}
            >
              <option value="">All tags</option>
              {tags.map((t) => (
                <option key={t.tag} value={t.tag}>#{t.tag} ({t.count})</option>
              ))}
            </select>
          )}
        </div>
      )}

      <ErrorBanner message={error} />

      {hits && (
        <p className="text-sm text-zinc-400" role="status">
          {hits.length === 0
            ? `No stored pages contain “${query}”.`
            : hits.length === MAX_HITS
              ? `Showing the ${MAX_HITS} most recent matches.`
              : `${hits.length} ${hits.length === 1 ? "page matches" : "pages match"}.`}
        </p>
      )}

      <ul className="space-y-2">
        {hits?.map((hit) => (
          <li key={`${hit.job_id}/${hit.index}`} className="card p-4">
            <Link
              to={`/jobs/${hit.job_id}?result=${hit.index}`}
              className="block break-all font-mono text-sm text-accent hover:underline"
            >
              <Highlight text={hit.url || `Result ${hit.index + 1}`} query={query} />
            </Link>
            {hit.snippet && (
              <p className="mt-1.5 break-words text-sm text-zinc-300">
                …<Highlight text={hit.snippet.replace(/\s+/g, " ")} query={query} />…
              </p>
            )}
            <p className="mt-1.5 text-xs text-zinc-500">
              {new Date(hit.created_at * 1000).toLocaleString()} · job {hit.job_id}
              {!hit.in_content && " · matched the URL only"}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
