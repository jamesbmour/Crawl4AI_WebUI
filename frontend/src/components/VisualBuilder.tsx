import { useRef, useState } from "react";
import { api } from "../lib/api";
import { ErrorBanner } from "./shared";
import { JsonBlock } from "./JsonBlock";

type Field = { name: string; selector?: string; type: string; attribute?: string };
type Props = { source: Record<string, unknown>; apply: (schema: object) => void };

function segment(el: Element) {
  const cls = Array.from(el.classList)
    .filter((c) => /^[a-z_-][\w-]*$/i.test(c))
    .slice(0, 2);
  return el.localName + cls.map((c) => "." + CSS.escape(c)).join("");
}

function relative(el: Element, parent: Element) {
  const parts = [];
  while (el !== parent && el.parentElement) {
    let part = segment(el);
    const peers = Array.from(el.parentElement.children);
    if (peers.filter((p) => p.matches(part)).length > 1) part += `:nth-child(${peers.indexOf(el) + 1})`;
    parts.unshift(part);
    el = el.parentElement;
  }
  return parts.join(" > ") || undefined;
}

const policy = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<style>body{background:white;color:#222}body *:hover:not(:has(*:hover)){outline:2px solid #f97316!important;cursor:crosshair!important}img{min-width:30px;min-height:25px}</style>`;

export function VisualBuilder({ source, apply }: Props) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [html, setHtml] = useState("");
  const [picked, setPicked] = useState<Element>();
  const [base, setBase] = useState("");
  const [fields, setFields] = useState<Field[]>([]);
  const [name, setName] = useState("");
  const [attr, setAttr] = useState("");
  const [preview, setPreview] = useState<unknown>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const schema = { name: "Visual selection", baseSelector: base, fields };
  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.post("/extraction/preview", { ...source, extraction: { type: "none" } });
      setHtml(res.html);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  const ancestors = [];
  for (
    let node: Element | null | undefined = picked;
    node && node.localName !== "html";
    node = node.parentElement
  ) {
    ancestors.push(segment(node));
  }
  const add = async () => {
    const parent = picked?.closest(base);
    if (!picked || !parent) return setError("Choose a field inside the selected record.");
    const field = {
      name: name.trim(),
      selector: relative(picked, parent),
      type: attr ? "attribute" : "text",
      attribute: attr || undefined,
    };
    const next = { ...schema, fields: [...fields.filter((f) => f.name !== field.name), field] };
    setLoading(true);
    setError("");
    try {
      const res = await api.post("/extraction/test", { ...source, extraction: { type: "css", schema: next } });
      setPreview(res.data);
      setFields(next.fields);
      setName("");
      apply(next);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  return (
    <div className="space-y-3 border-t border-surface-border pt-3">
      {!html ? (
        <button className="btn-secondary" disabled={loading} onClick={load}>
          {loading ? "Loading…" : "Build visually"}
        </button>
      ) : (
        <>
          <p className="text-sm">
            Click a field, choose its repeating container, then name it. The preview disables scripts and external
            assets.
          </p>
          <iframe
            className="w-full rounded-lg bg-white h-80"
            title="Select page elements"
            ref={frame}
            sandbox="allow-same-origin"
            srcDoc={policy + html}
            onLoad={() => {
              const doc = frame.current?.contentDocument;
              doc?.addEventListener(
                "click",
                (event) => {
                  event.preventDefault();
                  const el = event.target as Element;
                  if (!el.localName || el.localName === "html") return;
                  setPicked(el);
                  setError("");
                  setBase(
                    (current) =>
                      current || segment(el.parentElement?.localName === "html" ? el : el.parentElement || el),
                  );
                },
                true,
              );
            }}
          />
          {picked && (
            <div className="space-y-2">
              <p className="text-sm text-accent truncate">
                Selected · {segment(picked)} · {picked.textContent?.trim().slice(0, 120)}
              </p>
              <div className="grid gap-2 sm:grid-cols-4">
                <label className="label">
                  Record container
                  <select
                    className="input"
                    value={base}
                    disabled={!!fields.length}
                    onChange={(e) => setBase(e.target.value)}
                  >
                    {[...new Set([...ancestors, base])].map((s) => (
                      <option key={s} value={s}>
                        {s} ({picked.ownerDocument.querySelectorAll(s).length})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="label">
                  Field name
                  <input
                    className="input"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="price"
                  />
                </label>
                <label className="label">
                  Read
                  <select className="input" value={attr} onChange={(e) => setAttr(e.target.value)}>
                    <option value="">Text</option>
                    {["href", "src", "alt", "title", "value"].map((a) => (
                      <option key={a}>{a}</option>
                    ))}
                  </select>
                </label>
                <button className="btn-primary self-end" onClick={add} disabled={loading || !name.trim()}>
                  Add & preview
                </button>
              </div>
              <button
                className="btn-ghost"
                onClick={() => {
                  setFields([]);
                  setPreview(undefined);
                  setBase(segment(picked));
                }}
              >
                Start a new selection
              </button>
              {!!fields.length && (
                <p className="text-xs text-zinc-400">
                  Applied to Strategy below. Use Save to library to reuse these fields.
                </p>
              )}
              {preview !== undefined && (
                <div className="max-h-60 overflow-auto">
                  <JsonBlock data={preview} />
                </div>
              )}
            </div>
          )}
        </>
      )}
      <ErrorBanner message={error} />
    </div>
  );
}
