import { useEffect, useMemo, useState } from "react";
import { GitBranch, Loader2, Search, ZoomIn, ZoomOut } from "lucide-react";
import { api } from "../lib/api";
import { ErrorBanner } from "./shared";

interface GraphNode {
  id: string;
  index: number;
  url: string;
  title: string | null;
  label: string;
  domain: string;
  depth: number;
  success: boolean;
  status_code: number | null;
  score: number | null;
  markdown_length: number;
  internal_links: number;
  external_links: number;
}

interface GraphEdge {
  source: string;
  target: string;
  kind: "internal" | "external" | "inferred";
}

interface GraphResponse {
  job_id: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  depth_counts: Record<string, number>;
}

const COL_WIDTH = 260;
const ROW_HEIGHT = 64;
const NODE_W = 200;
const NODE_H = 44;
const PAD_X = 28;
const PAD_Y = 36;

function statusStroke(node: GraphNode): string {
  if (!node.success) return "#ef4444";
  if (node.status_code && node.status_code >= 400) return "#f59e0b";
  if (node.status_code && node.status_code >= 300) return "#38bdf8";
  return "#22c55e";
}

export function LinkGraph({
  jobId,
  selected,
  onSelect,
}: {
  jobId: string;
  selected: number | null;
  onSelect: (index: number) => void;
}) {
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [hovered, setHovered] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api
      .get(`/jobs/${jobId}/graph`, controller.signal)
      .then(setGraph)
      .catch((e: Error) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [jobId]);

  const layout = useMemo(() => {
    if (!graph) return { positions: new Map<string, { x: number; y: number; node: GraphNode }>(), depths: [] as number[], width: 600, height: 260 };
    const byDepth = new Map<number, GraphNode[]>();
    for (const node of graph.nodes) {
      const list = byDepth.get(node.depth) ?? [];
      list.push(node);
      byDepth.set(node.depth, list);
    }
    const depths = [...byDepth.keys()].sort((a, b) => a - b);
    const maxRows = Math.max(1, ...depths.map((d) => byDepth.get(d)?.length ?? 0));
    const width = Math.max(640, PAD_X * 2 + depths.length * COL_WIDTH);
    const height = Math.max(260, PAD_Y * 2 + maxRows * ROW_HEIGHT + 24);
    const positions = new Map<string, { x: number; y: number; node: GraphNode }>();

    depths.forEach((depth, colIdx) => {
      const colNodes = byDepth.get(depth) ?? [];
      colNodes.forEach((node, rowIdx) => {
        positions.set(node.id, {
          x: PAD_X + colIdx * COL_WIDTH,
          y: PAD_Y + 24 + rowIdx * ROW_HEIGHT,
          node,
        });
      });
    });

    return { positions, depths, width, height };
  }, [graph]);

  if (loading) {
    return (
      <div className="card flex items-center gap-2 p-6 text-sm text-zinc-400">
        <Loader2 size={15} className="animate-spin" /> Building link graph…
      </div>
    );
  }
  if (error) return <ErrorBanner message={error} />;
  if (!graph || graph.nodes.length === 0) {
    return <div className="card p-6 text-sm text-zinc-400">No crawled pages to visualize yet.</div>;
  }

  const needle = filter.trim().toLowerCase();
  const connected = new Set<string>();
  if (hovered) {
    connected.add(hovered);
    for (const e of graph.edges) {
      if (e.source === hovered) connected.add(e.target);
      if (e.target === hovered) connected.add(e.source);
    }
  }

  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border px-4 py-2.5">
        <div className="flex items-center gap-2 text-xs text-zinc-300">
          <GitBranch size={14} className="text-accent" />
          <span className="font-semibold">{graph.nodes.length} pages</span>
          <span className="text-zinc-500">·</span>
          <span>{graph.edges.length} links</span>
          <span className="text-zinc-500">·</span>
          <span className="text-zinc-400">
            {Object.entries(graph.depth_counts).map(([d, n]) => `d${d}: ${n}`).join(" · ")}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search size={13} className="pointer-events-none absolute left-2.5 top-2.5 text-zinc-500" />
            <input
              type="search"
              className="input !h-8 !py-1 pl-7 text-xs w-44"
              placeholder="Highlight URL…"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </div>
          <button
            type="button"
            className="btn-ghost !p-1.5"
            aria-label="Zoom out"
            onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))))}
          >
            <ZoomOut size={14} />
          </button>
          <span className="text-xs font-mono text-zinc-400 w-10 text-center">{Math.round(zoom * 100)}%</span>
          <button
            type="button"
            className="btn-ghost !p-1.5"
            aria-label="Zoom in"
            onClick={() => setZoom((z) => Math.min(1.75, Number((z + 0.15).toFixed(2))))}
          >
            <ZoomIn size={14} />
          </button>
        </div>
      </div>

      <div className="overflow-auto max-h-[540px] bg-zinc-950/60 p-2">
        <svg
          width={layout.width * zoom}
          height={layout.height * zoom}
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          className="block select-none"
        >
          {/* Depth column headers */}
          {layout.depths.map((depth, colIdx) => (
            <text
              key={depth}
              x={PAD_X + colIdx * COL_WIDTH}
              y={22}
              fill="#71717a"
              fontSize="11"
              fontFamily="ui-monospace, SFMono-Regular, monospace"
            >
              DEPTH {depth} ({graph.depth_counts[String(depth)] ?? 0})
            </text>
          ))}

          {/* Edges */}
          {graph.edges.map((edge, idx) => {
            const src = layout.positions.get(edge.source);
            const dst = layout.positions.get(edge.target);
            if (!src || !dst) return null;
            const x1 = src.x + NODE_W;
            const y1 = src.y + NODE_H / 2;
            const x2 = dst.x;
            const y2 = dst.y + NODE_H / 2;
            const dx = Math.max(40, Math.abs(x2 - x1) * 0.45);
            const path = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
            const active = hovered && (edge.source === hovered || edge.target === hovered);
            const dimmed = hovered && !active;
            return (
              <path
                key={idx}
                d={path}
                fill="none"
                stroke={active ? "#60a5fa" : edge.kind === "external" ? "#a855f7" : edge.kind === "inferred" ? "#3f3f46" : "#52525b"}
                strokeWidth={active ? 2 : 1.25}
                strokeDasharray={edge.kind === "inferred" ? "4 4" : undefined}
                opacity={dimmed ? 0.15 : active ? 0.95 : 0.5}
              />
            );
          })}

          {/* Nodes */}
          {graph.nodes.map((node) => {
            const pos = layout.positions.get(node.id);
            if (!pos) return null;
            const isSelected = selected === node.index;
            const matches = !needle || node.url.toLowerCase().includes(needle) || (node.title ?? "").toLowerCase().includes(needle);
            const dimmed = (!matches) || (hovered !== null && !connected.has(node.id));
            const stroke = isSelected ? "#60a5fa" : statusStroke(node);
            return (
              <g
                key={node.id}
                transform={`translate(${pos.x}, ${pos.y})`}
                onClick={() => onSelect(node.index)}
                onMouseEnter={() => setHovered(node.id)}
                onMouseLeave={() => setHovered(null)}
                style={{ cursor: "pointer", opacity: dimmed ? 0.25 : 1 }}
              >
                <title>{`${node.url}\nStatus: ${node.status_code ?? (node.success ? "OK" : "ERR")}\nLinks: ${node.internal_links} internal, ${node.external_links} external`}</title>
                <rect
                  width={NODE_W}
                  height={NODE_H}
                  rx={8}
                  fill={isSelected ? "#1e293b" : "#18181b"}
                  stroke={stroke}
                  strokeWidth={isSelected ? 2 : 1.25}
                />
                <circle cx={12} cy={NODE_H / 2} r={4} fill={statusStroke(node)} />
                <text
                  x={22}
                  y={19}
                  fill="#e4e4e7"
                  fontSize="11"
                  fontFamily="ui-monospace, SFMono-Regular, monospace"
                >
                  {node.label.length > 24 ? `${node.label.slice(0, 23)}…` : node.label}
                </text>
                <text x={22} y={34} fill="#71717a" fontSize="10">
                  {node.status_code ?? (node.success ? "OK" : "FAIL")} · {(node.markdown_length / 1000).toFixed(1)}k chars
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      <div className="flex flex-wrap items-center gap-4 border-t border-surface-border px-4 py-2 text-xs text-zinc-500">
        <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-green-500" /> 2xx OK</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-sky-400" /> 3xx Redirect</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-amber-500" /> 4xx/5xx</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-red-500" /> Failed</span>
        <span className="ml-auto">Click any node to inspect its crawled content below.</span>
      </div>
    </div>
  );
}
