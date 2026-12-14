import { useMemo, useState } from "react";
import { Check, Code2, Copy, X } from "lucide-react";
import { generateCurl, generatePython, generateTypeScript, type CodegenInput } from "../lib/codegen";

type Lang = "python" | "curl" | "typescript";

export function CodeSnippetButton({ input }: { input: CodegenInput }) {
  const [open, setOpen] = useState(false);
  const [lang, setLang] = useState<Lang>("python");
  const [copied, setCopied] = useState(false);

  const code = useMemo(() => {
    if (!open) return "";
    if (lang === "python") return generatePython(input);
    if (lang === "curl") return generateCurl(input);
    return generateTypeScript(input);
  }, [open, lang, input]);

  const copy = async () => {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <>
      <button type="button" className="btn-secondary !py-1.5 text-xs" onClick={() => setOpen(true)}>
        <Code2 size={14} aria-hidden="true" /> Export code
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Export crawl as code"
          onClick={(e) => {
            if (e.target === e.currentTarget) setOpen(false);
          }}
        >
          <div className="card w-full max-w-3xl max-h-[85vh] flex flex-col overflow-hidden shadow-2xl">
            <div className="flex items-center justify-between border-b border-surface-border px-4 py-3">
              <div className="flex items-center gap-2">
                <Code2 size={16} className="text-accent" />
                <h2 className="text-sm font-semibold text-zinc-100">Export crawl as code</h2>
              </div>
              <button type="button" className="btn-ghost !p-1.5" aria-label="Close" onClick={() => setOpen(false)}>
                <X size={16} />
              </button>
            </div>
            <div className="flex items-center justify-between gap-2 border-b border-surface-border px-4 py-2">
              <div className="flex gap-1">
                {(
                  [
                    ["python", "Python (crawl4ai)"],
                    ["curl", "cURL (REST API)"],
                    ["typescript", "TypeScript (fetch)"],
                  ] as [Lang, string][]
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={`tab text-xs ${lang === id ? "tab-active" : ""}`}
                    onClick={() => setLang(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button type="button" className="btn-secondary !py-1 text-xs" onClick={copy}>
                {copied ? <Check size={13} className="text-green-400" /> : <Copy size={13} />}
                {copied ? "Copied" : "Copy"}
              </button>
            </div>
            <pre className="flex-1 overflow-auto bg-zinc-950/80 p-4 font-mono text-xs leading-relaxed text-zinc-200">
              <code>{code}</code>
            </pre>
          </div>
        </div>
      )}
    </>
  );
}
