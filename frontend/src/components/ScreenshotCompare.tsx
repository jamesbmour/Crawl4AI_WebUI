import { useEffect, useRef, useState } from "react";
import { api, fetchBlob } from "../lib/api";
import { ErrorBanner } from "./shared";

type Capture = { job_id: string; index: number; created_at: number };
const bitmap = async (job: string, index: number) =>
  createImageBitmap(await fetchBlob(`/jobs/${job}/artifacts/${index}/screenshot.png`));

export function ScreenshotCompare({ jobId, index }: { jobId: string; index: number }) {
  const [history, setHistory] = useState<Capture[]>([]);
  const [choice, setChoice] = useState(-1);
  const [split, setSplit] = useState(50);
  const [highlight, setHighlight] = useState(false);
  const [error, setError] = useState("");
  const [changed, setChanged] = useState("");
  const base = useRef<HTMLCanvasElement>(null);
  const overlay = useRef<HTMLCanvasElement>(null);
  const previous = history[choice];
  useEffect(() => {
    api
      .get(`/jobs/${jobId}/results/${index}/screenshots`)
      .then(setHistory)
      .catch((e) => setError(e.message));
  }, [jobId, index]);

  useEffect(() => {
    let stale = false;
    setChanged("");
    setError("");
    const draw = async () => {
      const current = await bitmap(jobId, index);
      let other: ImageBitmap | undefined;
      try {
        if (previous) other = await bitmap(previous.job_id, previous.index);
        if (stale) return;
        const w = Math.max(current.width, other?.width || 0);
        const h = Math.max(current.height, other?.height || 0);
        const scale = Math.min(1, Math.sqrt(8000000 / (w * h)), 16000 / h, 16000 / w);
        const paint = (canvas: HTMLCanvasElement, img: ImageBitmap) => {
          canvas.width = Math.ceil(w * scale);
          canvas.height = Math.ceil(h * scale);
          const ctx = canvas.getContext("2d")!;
          ctx.drawImage(img, 0, 0, img.width * scale, img.height * scale);
          return ctx;
        };
        const ctx = paint(base.current!, current);
        if (!other) return;
        const old = paint(overlay.current!, other);
        if (!highlight) return;
        const { width, height } = ctx.canvas;
        const pixels = ctx.getImageData(0, 0, width, height);
        const a = pixels.data,
          b = old.getImageData(0, 0, width, height).data;
        let count = 0;
        for (let i = 0; i < a.length; i += 4) {
          if (
            Math.abs(a[i] - b[i]) +
              Math.abs(a[i + 1] - b[i + 1]) +
              Math.abs(a[i + 2] - b[i + 2]) +
              Math.abs(a[i + 3] - b[i + 3]) >
            45
          ) {
            a[i] = 255;
            a[i + 1] = 50;
            a[i + 2] = 100;
            a[i + 3] = 255;
            count++;
          } else a[i + 3] = 110;
        }
        ctx.putImageData(pixels, 0, 0);
        setChanged(((count * 100) / (width * height)).toFixed(2) + "% of preview pixels changed");
      } finally {
        current.close();
        other?.close();
      }
    };
    draw().catch((e) => {
      if (!stale) setError(e.message);
    });
    return () => {
      stale = true;
    };
  }, [jobId, index, previous, highlight]);

  return (
    <div className="space-y-3 text-sm">
      <div className="sticky top-0 z-10 rounded-lg bg-surface-overlay p-2 space-y-2">
        <select
          className="input"
          aria-label="Compare screenshot"
          value={choice}
          onChange={(e) => setChoice(+e.target.value)}
        >
          <option value={-1}>Current screenshot{!history.length && " · no other captures for this URL"}</option>
          {history.map((shot, i) => (
            <option key={i} value={i}>
              Compare with {new Date(shot.created_at * 1000).toLocaleString()} · {shot.job_id}
            </option>
          ))}
        </select>
        {previous && (
          <>
            <label>
              <input type="checkbox" checked={highlight} onChange={(e) => setHighlight(e.target.checked)} />{" "}
              Highlight changes · {changed}
            </label>
            {!highlight && (
              <label className="flex items-center gap-3">
                Selected
                <input
                  className="flex-1 min-w-0"
                  type="range"
                  aria-label="Comparison split"
                  value={split}
                  onChange={(e) => setSplit(+e.target.value)}
                />
                Current
              </label>
            )}
          </>
        )}
      </div>
      <ErrorBanner message={error} />
      <div className="relative">
        <canvas className="w-full" ref={base} aria-label="Current screenshot" />
        <canvas
          className="absolute top-0 left-0 w-full bg-zinc-900"
          hidden={!previous || highlight}
          ref={overlay}
          style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}
        />
        {previous && !highlight && (
          <span className="absolute inset-y-0 border-l-2 border-orange-500" style={{ left: split + "%" }} />
        )}
      </div>
    </div>
  );
}
