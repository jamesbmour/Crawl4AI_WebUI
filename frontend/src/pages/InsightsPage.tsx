import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Download, Plus, X } from "lucide-react";
import { api, download } from "../lib/api";
import { ErrorBanner } from "../components/shared";

type Page = { job: string; index: number; url: string; title: string; score: number | null; issues: string[] };
type Row = { page: number; data: Record<string, unknown> };
type Report = {
  pages: Page[];
  rows: Row[];
  expected: string[];
  empty: number[];
  groups: { page: number; matches: { page: number; similarity: number; exact: boolean }[] }[];
};
const tabs = ["SEO audit", "Duplicates", "Dataset", "Quality"];
const display = (v: unknown) => (v == null ? "" : typeof v === "string" ? v : JSON.stringify(v));

function Source({ page }: { page: Page }) {
  return (
    <Link className="text-accent break-all hover:underline" to={`/jobs/${page.job}?result=${page.index}`}>
      {page.url || "Page"}{" "}
      <span className="text-zinc-500">
        · {page.job} #{page.index}
      </span>
    </Link>
  );
}

export default function InsightsPage() {
  const [params, setParams] = useSearchParams();
  const selected = params.getAll("job");
  const [jobs, setJobs] = useState<any[]>([]);
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState("");
  const [tab, setTab] = useState(tabs[0]);
  useEffect(() => {
    api
      .get("/jobs")
      .then(setJobs)
      .catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    setReport(undefined);
    if (!params.has("job")) return;
    const controller = new AbortController();
    setError("");
    api
      .post("/insights", { jobs: params.getAll("job") }, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setReport(data);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [params]);

  return (
    <div className="space-y-4">
      <header>
        <h1 className="page-title">Crawl insights</h1>
        <p className="text-sm text-zinc-400">
          Review saved pages and combine extracted records across up to 20 jobs.
        </p>
      </header>
      <section className="card space-y-3 p-4">
        <label className="flex items-center gap-2">
          <Plus size={16} />
          <select
            className="input min-w-0"
            aria-label="Add job"
            value=""
            disabled={selected.length >= 20}
            onChange={(e) => setParams({ job: [...selected, e.target.value] })}
          >
            <option value="">Add a recent job…</option>
            {jobs
              .filter((j) => !selected.includes(j.id) && j.completed_urls)
              .map((j) => (
                <option key={j.id} value={j.id}>
                  {j.id} · {j.payload.url || j.payload.workflow?.domain || j.type} · {j.completed_urls} pages
                </option>
              ))}
          </select>
        </label>
        <div className="flex flex-wrap gap-2">
          {selected.map((id) => (
            <button
              className="btn-secondary text-xs"
              key={id}
              onClick={() => setParams({ job: selected.filter((v) => v !== id) })}
            >
              {id} <X size={13} />
            </button>
          ))}
        </div>
        <p className="text-xs text-zinc-400">Changing jobs resets edits. Download your dataset first.</p>
      </section>
      <ErrorBanner message={error} />
      {selected.length > 0 && !report && !error && <p role="status">Analyzing saved pages…</p>}
      {report && (
        <>
          <div className="flex flex-wrap gap-1">
            {tabs.map((t) => (
              <button key={t} className={`tab ${tab === t ? "tab-active" : ""}`} onClick={() => setTab(t)}>
                {t}
              </button>
            ))}
          </div>
          <Results key={selected.join(",")} report={report} tab={tab} />
        </>
      )}
    </div>
  );
}

function Results({ report, tab }: { report: Report; tab: string }) {
  const { pages, groups, rows, empty, expected } = report;
  const [edits, setEdits] = useState<Record<number, Record<string, string>>>({});
  const [hidden, setHidden] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [unique, setUnique] = useState(false);
  const [sort, setSort] = useState({ field: "", direction: 1 });
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  const fields = useMemo(() => [...new Set([...expected, ...rows.flatMap((r) => Object.keys(r.data))])], [report]);
  const duplicates = useMemo(() => new Set(groups.flatMap((g) => g.matches.map((m) => m.page))), [groups]);
  const columns = fields.filter((f) => !hidden.includes(f));
  const cell = (id: number, f: string) =>
    edits[id] && Object.prototype.hasOwnProperty.call(edits[id], f) ? edits[id][f] : display(rows[id].data[f]);
  const visible = useMemo(() => {
    const ids = rows
      .map((_, i) => i)
      .filter(
        (i) =>
          (!unique || !duplicates.has(rows[i].page)) &&
          (!filter || fields.some((f) => cell(i, f).toLowerCase().includes(filter.toLowerCase()))),
      );
    if (sort.field) {
      const collator = new Intl.Collator(undefined, { numeric: true });
      ids.sort((a, b) => sort.direction * collator.compare(cell(a, sort.field), cell(b, sort.field)));
    }
    return ids;
  }, [edits, filter, unique, sort, rows]);
  const exportSheet = () => {
    setError("");
    download("/insights/excel", "dataset.xlsx", {
      columns: ["Source URL", ...columns],
      rows: visible.map((i) => [pages[rows[i].page].url, ...columns.map((f) => cell(i, f))]),
    }).catch((e) => setError(e.message));
  };
  const noData = (
    <p className="text-sm text-zinc-400">
      No records found. Run a crawl with an extraction schema to populate the dataset.
    </p>
  );
  if (tab === "SEO audit")
    return (
      <section className="card divide-y divide-surface-border text-sm">
        <p className="p-4 text-zinc-400">
          {pages.length} pages · Each issue deducts 10 points. Broken links include only selected targets with HTTP
          errors.
        </p>
        {pages.map((page, i) => (
          <div className="flex items-start gap-4 p-4" key={i}>
            <strong className={page.score === 100 ? "text-green-400" : "text-amber-400"}>
              {page.score ?? "N/A"}
            </strong>
            <div className="space-y-1 min-w-0">
              <Source page={page} />
              <p>{page.title}</p>
              {page.issues.map((issue) => (
                <p className="text-zinc-400 break-all" key={issue}>
                  {issue}
                </p>
              ))}
            </div>
          </div>
        ))}
      </section>
    );
  if (tab === "Duplicates")
    return (
      <section className="card p-4 space-y-4 text-sm">
        <p>
          {duplicates.size} duplicate pages across {groups.length} groups · 85% minimum overlap in three-word
          phrases
        </p>
        {groups.map((g) => (
          <div className="border-t border-surface-border pt-3 space-y-2" key={g.page}>
            <p>
              Keep · <Source page={pages[g.page]} />
            </p>
            {g.matches.map((m) => (
              <p key={m.page}>
                {m.exact ? "Identical" : m.similarity + "% similar"} · <Source page={pages[m.page]} />
              </p>
            ))}
          </div>
        ))}
        <p className="text-zinc-400">
          Use “Exclude duplicate pages” in Dataset to export just the first page of each group.
        </p>
        <button
          className="btn-secondary"
          onClick={() => {
            const lines = pages.flatMap((p, i) => (duplicates.has(i) ? [] : [JSON.stringify(p)]));
            const a = document.createElement("a");
            a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "application/x-ndjson" }));
            a.download = "unique-pages.jsonl";
            a.click();
            setTimeout(() => URL.revokeObjectURL(a.href), 30000);
          }}
        >
          Export unique page index
        </button>
      </section>
    );
  if (tab === "Quality")
    return (
      <section className="card p-4 text-sm space-y-4">
        <p>
          {rows.length} original records · {empty.length} successful pages without records
        </p>
        {!rows.length && noData}
        <p className="text-xs text-zinc-400">
          Checks use the most common non-empty type per field, plus email and absolute URL formats for named
          fields. Missing pages count once per field.
        </p>
        {fields.map((f) => {
          const types = new Map<string, number>();
          const kind = (v: unknown) => (Array.isArray(v) ? "array" : typeof v);
          const values = rows.map((r) => r.data[f]);
          for (const v of values) if (display(v).trim()) types.set(kind(v), (types.get(kind(v)) || 0) + 1);
          const common = [...types].sort((a, b) => b[1] - a[1])[0]?.[0];
          let missing = empty.length,
            invalid = 0;
          const bad = new Set(empty);
          values.forEach((v, i) => {
            const str = display(v).trim();
            if (!str || str === "[]" || str === "{}") missing++;
            else if (
              kind(v) !== common ||
              (/email$/i.test(f) && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(str)) ||
              (/url$/i.test(f) && !/^https?:\/\/[^\s/]+/i.test(str))
            )
              invalid++;
            else return;
            bad.add(rows[i].page);
          });
          const total = rows.length + empty.length;
          const rate = total ? Math.round((100 * (total - missing - invalid)) / total) : 0;
          return (
            <details key={f}>
              <summary className="cursor-pointer break-all">
                <b>{f}</b> · {common || "No matches — check selector"} · {rate}% valid · {missing} missing ·{" "}
                {invalid} invalid
                <div className="mt-2 h-1 rounded bg-surface-overlay">
                  <div className="h-full bg-accent" style={{ width: rate + "%" }} />
                </div>
              </summary>
              {[...bad].map((i) => (
                <p className="mt-2" key={i}>
                  <Source page={pages[i]} />
                </p>
              ))}
            </details>
          );
        })}
        {empty.length > 0 && (
          <details>
            <summary>Pages with no matches</summary>
            {empty.map((i) => (
              <p key={i}>
                <Source page={pages[i]} />
              </p>
            ))}
          </details>
        )}
      </section>
    );
  if (!rows.length) return noData;
  return (
    <section className="card p-4 space-y-3 text-sm min-w-0">
      <div className="flex gap-3 flex-wrap items-center">
        <input
          className="input flex-1 min-w-40"
          placeholder="Filter records…"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            setOffset(0);
          }}
        />
        <label>
          <input
            type="checkbox"
            checked={unique}
            onChange={(e) => {
              setUnique(e.target.checked);
              setOffset(0);
            }}
          />{" "}
          Exclude duplicate pages
        </label>
        <button className="btn-primary" onClick={exportSheet} disabled={!visible.length}>
          <Download size={15} /> Excel · {visible.length} rows
        </button>
      </div>
      <ErrorBanner message={error} />
      <details>
        <summary className="cursor-pointer text-zinc-400">Columns · {columns.length} visible</summary>
        <div className="flex gap-3 flex-wrap py-2">
          {fields.map((f) => (
            <label key={f}>
              <input
                type="checkbox"
                checked={columns.includes(f)}
                onChange={(e) => setHidden(e.target.checked ? hidden.filter((v) => v !== f) : [...hidden, f])}
              />{" "}
              {f}
            </label>
          ))}
        </div>
      </details>
      <p className="text-xs text-zinc-400">Click a header to sort. Cell edits apply to the Excel download only.</p>
      <div className="overflow-auto max-h-[55vh]">
        <table className="text-left w-full">
          <thead className="sticky top-0 bg-surface-overlay">
            <tr>
              <th className="p-2">Source</th>
              {columns.map((f) => (
                <th key={f} className="p-2">
                  <button
                    onClick={() => {
                      setSort({ field: f, direction: sort.field === f ? -sort.direction : 1 });
                      setOffset(0);
                    }}
                  >
                    {f} {sort.field === f ? (sort.direction === 1 ? "↑" : "↓") : ""}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.slice(offset, offset + 50).map((i) => (
              <tr key={i} className="border-b border-surface-border">
                <td className="px-2 min-w-48 text-xs">
                  <Source page={pages[rows[i].page]} />
                </td>
                {columns.map((f) => (
                  <td key={f}>
                    <input
                      className="input !bg-transparent min-w-44"
                      aria-label={f + " row " + (i + 1)}
                      value={cell(i, f)}
                      onChange={(e) => setEdits({ ...edits, [i]: { ...edits[i], [f]: e.target.value } })}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex items-center gap-2">
        <button className="btn-secondary" disabled={!offset} onClick={() => setOffset(offset - 50)}>
          Previous
        </button>
        {visible.length ? offset + 1 : 0}–{Math.min(offset + 50, visible.length)} of {visible.length}
        <button
          className="btn-secondary"
          disabled={offset + 50 >= visible.length}
          onClick={() => setOffset(offset + 50)}
        >
          Next
        </button>
      </div>
    </section>
  );
}
