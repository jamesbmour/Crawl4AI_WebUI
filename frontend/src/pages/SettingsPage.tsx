import { useEffect, useState, type FormEvent } from "react";
import {
  Bell, Check, Copy, KeyRound, Loader2, Plus, Save, Send, Shield, Terminal, Trash2, Upload,
} from "lucide-react";
import { api } from "../lib/api";
import { ErrorBanner } from "../components/shared";
import { JsonBlock } from "../components/JsonBlock";

const PROVIDER_EXAMPLES = [
  "openai/gpt-4o-mini",
  "anthropic/claude-sonnet-5",
  "gemini/gemini-2.0-flash",
  "groq/llama-3.3-70b-versatile",
  "ollama/llama3.3",
  "deepseek/deepseek-chat",
];

type SettingsTab = "general" | "webhooks" | "auth" | "mcp";

export default function SettingsPage() {
  const [tab, setTab] = useState<SettingsTab>("general");
  const [settings, setSettings] = useState<any>(null);
  const [form, setForm] = useState<Record<string, any>>({});
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [meta, setMeta] = useState<any>(null);
  const [profiles, setProfiles] = useState<any[]>([]);
  const [expanded, setExpanded] = useState<number | null>(null);

  // Webhooks state
  const [webhooks, setWebhooks] = useState<any[]>([]);
  const [whName, setWhName] = useState("");
  const [whUrl, setWhUrl] = useState("");
  const [whFormat, setWhFormat] = useState<"json" | "slack" | "discord">("json");
  const [whEvents, setWhEvents] = useState<string[]>(["job.completed", "job.failed", "content.changed"]);
  const [whSecret, setWhSecret] = useState("");
  const [whDeliveries, setWhDeliveries] = useState<Record<number, any[]>>({});
  const [whTesting, setWhTesting] = useState<number | null>(null);

  // Auth profiles state
  const [authProfiles, setAuthProfiles] = useState<any[]>([]);
  const [apName, setApName] = useState("");
  const [apDomain, setApDomain] = useState("");
  const [apRawImport, setApRawImport] = useState("");
  const [apHeaders, setApHeaders] = useState<Record<string, string>>({});
  const [apCookies, setApCookies] = useState<any[]>([]);
  const [apStorageState, setApStorageState] = useState<any>(null);
  const [apImportMsg, setApImportMsg] = useState<string | null>(null);

  // API keys & MCP state
  const [apiKeys, setApiKeys] = useState<any[]>([]);
  const [newKeyName, setNewKeyName] = useState("");
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [localBrowserKey, setLocalBrowserKey] = useState(() => localStorage.getItem("c4ai:api_key") ?? "");
  const [copiedMcp, setCopiedMcp] = useState(false);

  const loadAll = () => {
    api.get("/settings").then((s) => {
      setSettings(s);
      setForm({
        llm_provider: s.llm_provider,
        llm_api_token: s.llm_api_token,
        llm_base_url: s.llm_base_url,
        llm_temperature: s.llm_temperature,
        llm_max_tokens: s.llm_max_tokens,
        require_api_key: !!s.require_api_key,
      });
    });
    api.get("/meta").then(setMeta).catch(() => {});
    api.get("/profiles").then(setProfiles).catch(() => {});
    api.get("/webhooks").then(setWebhooks).catch(() => {});
    api.get("/auth-profiles").then(setAuthProfiles).catch(() => {});
    api.get("/keys").then(setApiKeys).catch(() => {});
  };

  useEffect(() => {
    loadAll();
  }, []);

  const save = async (override?: Record<string, any>) => {
    setSaving(true);
    setError(null);
    try {
      const s = await api.put("/settings", override ?? form);
      setSettings(s);
      setSaved(true);
      setTimeout(() => setSaved(false), 1500);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const addWebhook = async (e: FormEvent) => {
    e.preventDefault();
    if (!whName.trim() || !whUrl.trim()) return;
    setError(null);
    try {
      await api.post("/webhooks", {
        name: whName.trim(),
        url: whUrl.trim(),
        format: whFormat,
        events: whEvents,
        secret: whSecret.trim() || null,
        enabled: true,
      });
      setWhName("");
      setWhUrl("");
      setWhSecret("");
      setWebhooks(await api.get("/webhooks"));
    } catch (err: any) {
      setError(err.message);
    }
  };

  const testWebhook = async (id: number) => {
    setWhTesting(id);
    setError(null);
    try {
      await api.post(`/webhooks/${id}/test`);
      const deliveries = await api.get(`/webhooks/${id}/deliveries`);
      setWhDeliveries((prev) => ({ ...prev, [id]: deliveries }));
    } catch (err: any) {
      setError(err.message);
    } finally {
      setWhTesting(null);
    }
  };

  const toggleDeliveries = async (id: number) => {
    if (whDeliveries[id]) {
      const next = { ...whDeliveries };
      delete next[id];
      setWhDeliveries(next);
      return;
    }
    const rows = await api.get(`/webhooks/${id}/deliveries`).catch(() => []);
    setWhDeliveries((prev) => ({ ...prev, [id]: rows }));
  };

  const parseAuthImport = async () => {
    if (!apRawImport.trim()) return;
    setError(null);
    setApImportMsg(null);
    try {
      const res = await api.post("/auth-profiles/import", {
        content: apRawImport,
        format: "auto",
        default_domain: apDomain.trim() || undefined,
      });
      setApCookies(res.cookies ?? []);
      setApHeaders(res.headers ?? {});
      setApStorageState(res.storage_state ?? null);
      setApImportMsg(
        `Parsed ${(res.cookies ?? []).length} cookies, ${Object.keys(res.headers ?? {}).length} headers${res.storage_state ? ", + Playwright storage_state" : ""}.`
      );
    } catch (err: any) {
      setError(err.message);
    }
  };

  const createAuthProfile = async (e: FormEvent) => {
    e.preventDefault();
    if (!apName.trim()) return;
    setError(null);
    try {
      await api.post("/auth-profiles", {
        name: apName.trim(),
        domain: apDomain.trim() || null,
        headers: apHeaders,
        cookies: apCookies,
        storage_state: apStorageState,
      });
      setApName("");
      setApDomain("");
      setApRawImport("");
      setApHeaders({});
      setApCookies([]);
      setApStorageState(null);
      setApImportMsg(null);
      setAuthProfiles(await api.get("/auth-profiles"));
    } catch (err: any) {
      setError(err.message);
    }
  };

  const createApiKey = async (e: FormEvent) => {
    e.preventDefault();
    if (!newKeyName.trim()) return;
    setError(null);
    try {
      const res = await api.post("/keys", { name: newKeyName.trim() });
      setCreatedKey(res.key);
      setNewKeyName("");
      setApiKeys(await api.get("/keys"));
    } catch (err: any) {
      setError(err.message);
    }
  };

  const origin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8742";
  const mcpConfigSnippet = JSON.stringify(
    {
      mcpServers: {
        "crawl4ai-studio": {
          url: `${origin}/mcp`,
          headers: createdKey ? { Authorization: `Bearer ${createdKey}` } : {},
        },
      },
    },
    null,
    2
  );

  if (!settings) return <p className="text-sm text-zinc-500">Loading…</p>;

  return (
    <div className="space-y-6 max-w-3xl">
      <header>
        <h1 className="page-title">Settings</h1>
        <p className="text-sm text-zinc-500">
          LLM provider, presets, webhooks, auth profiles, and built-in MCP server
          {meta?.crawl4ai_version && <> · crawl4ai v{meta.crawl4ai_version}</>}
        </p>
      </header>

      <div className="flex flex-wrap gap-1 border-b border-surface-border pb-2">
        {(
          [
            ["general", "LLM & Presets", Save],
            ["webhooks", `Webhooks (${webhooks.length})`, Bell],
            ["auth", `Auth Profiles (${authProfiles.length})`, KeyRound],
            ["mcp", "API Keys & MCP", Terminal],
          ] as [SettingsTab, string, any][]
        ).map(([id, label, Icon]) => (
          <button
            key={id}
            type="button"
            className={`tab text-xs inline-flex items-center gap-1.5 ${tab === id ? "tab-active" : ""}`}
            onClick={() => {
              setError(null);
              setTab(id);
            }}
          >
            <Icon size={13} /> {label}
          </button>
        ))}
      </div>

      <ErrorBanner message={error} />

      {/* TAB 1: GENERAL / LLM / PRESETS */}
      {tab === "general" && (
        <div className="space-y-6">
          <div className="card p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-zinc-200">LLM provider</h3>
              {settings.llm_configured ? (
                <span className="text-xs text-green-400 flex items-center gap-1">
                  <Check size={13} /> configured
                </span>
              ) : (
                <span className="text-xs text-yellow-400">not configured — LLM features disabled</span>
              )}
            </div>
            <div>
              <label className="label">Provider (LiteLLM format)</label>
              <input
                className="input"
                list="providers"
                placeholder="openai/gpt-4o-mini"
                value={form.llm_provider ?? ""}
                onChange={(e) => setForm({ ...form, llm_provider: e.target.value })}
              />
              <datalist id="providers">
                {PROVIDER_EXAMPLES.map((p) => (
                  <option key={p} value={p} />
                ))}
              </datalist>
            </div>
            <div>
              <label className="label">API key (stored locally in data/settings.json)</label>
              <input
                className="input font-mono"
                type="password"
                placeholder="sk-…  (empty for Ollama / env vars)"
                value={form.llm_api_token ?? ""}
                onChange={(e) => setForm({ ...form, llm_api_token: e.target.value })}
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="label">Base URL (optional)</label>
                <input
                  className="input"
                  placeholder="http://localhost:11434"
                  value={form.llm_base_url ?? ""}
                  onChange={(e) => setForm({ ...form, llm_base_url: e.target.value })}
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="label">Temperature</label>
                  <input
                    type="number"
                    step={0.1}
                    className="input"
                    value={form.llm_temperature ?? ""}
                    onChange={(e) =>
                      setForm({ ...form, llm_temperature: e.target.value === "" ? null : Number(e.target.value) })
                    }
                  />
                </div>
                <div>
                  <label className="label">Max tokens</label>
                  <input
                    type="number"
                    className="input"
                    value={form.llm_max_tokens ?? ""}
                    onChange={(e) =>
                      setForm({ ...form, llm_max_tokens: e.target.value === "" ? null : Number(e.target.value) })
                    }
                  />
                </div>
              </div>
            </div>
            <button className="btn-primary" onClick={() => save()} disabled={saving}>
              {saving ? <Loader2 size={15} className="animate-spin" /> : saved ? <Check size={15} /> : <Save size={15} />}
              {saved ? "Saved" : "Save settings"}
            </button>
          </div>

          <div className="card p-5 space-y-3">
            <h3 className="text-sm font-semibold text-zinc-200">Crawl presets</h3>
            <p className="text-xs text-zinc-400">
              Named copies of the crawl settings. Save and apply them from the Presets menu on Scrape, Batch crawl or Deep crawl.
            </p>
            {profiles.length === 0 && <p className="text-sm text-zinc-400">No presets saved yet.</p>}
            {profiles.map((p) => (
              <div key={p.id} className="rounded-lg border border-surface-border">
                <div className="flex items-center gap-2 px-3 py-2">
                  <button className="text-sm text-zinc-200 hover:text-accent" onClick={() => setExpanded(expanded === p.id ? null : p.id)}>
                    {p.name}
                  </button>
                  <span className="text-xs text-zinc-600">{new Date(p.updated_at * 1000).toLocaleDateString()}</span>
                  <button
                    className="btn-ghost !p-1.5 text-red-400 ml-auto"
                    aria-label={`Delete preset ${p.name}`}
                    onClick={async () => {
                      await api.delete(`/profiles/${p.id}`);
                      setProfiles(await api.get("/profiles"));
                    }}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
                {expanded === p.id && (
                  <div className="px-3 pb-3">
                    <JsonBlock data={p.config} />
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="card p-5">
            <h3 className="text-sm font-semibold text-zinc-200 mb-1">Security note</h3>
            <p className="text-xs text-zinc-500 leading-relaxed">
              This server executes arbitrary JavaScript in a browser and can read local files via file:// URLs. It binds to
              127.0.0.1 by default — enable API key authentication under API Keys &amp; MCP before exposing it.
            </p>
          </div>
        </div>
      )}

      {/* TAB 2: WEBHOOKS */}
      {tab === "webhooks" && (
        <div className="space-y-5">
          <form onSubmit={addWebhook} className="card p-5 space-y-4">
            <h3 className="text-sm font-semibold text-zinc-200">Add webhook</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="label">Name</label>
                <input className="input" placeholder="Slack alerts" value={whName} onChange={(e) => setWhName(e.target.value)} required />
              </div>
              <div>
                <label className="label">Payload format</label>
                <select className="input" value={whFormat} onChange={(e) => setWhFormat(e.target.value as any)}>
                  <option value="json">Generic JSON (HMAC signed)</option>
                  <option value="slack">Slack Incoming Webhook</option>
                  <option value="discord">Discord Webhook</option>
                </select>
              </div>
            </div>
            <div>
              <label className="label">Endpoint URL</label>
              <input className="input font-mono" placeholder="https://hooks.slack.com/services/…" value={whUrl} onChange={(e) => setWhUrl(e.target.value)} required />
            </div>
            <div>
              <label className="label">Signing secret (optional — adds X-Crawl4AI-Signature header)</label>
              <input className="input font-mono" type="password" placeholder="whsec_…" value={whSecret} onChange={(e) => setWhSecret(e.target.value)} />
            </div>
            <div>
              <span className="label">Trigger events</span>
              <div className="flex flex-wrap gap-4 pt-1 text-xs text-zinc-300">
                {["job.completed", "job.failed", "content.changed", "rule.matched"].map((ev) => (
                  <label key={ev} className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={whEvents.includes(ev)}
                      onChange={(e) =>
                        setWhEvents(e.target.checked ? [...whEvents, ev] : whEvents.filter((x) => x !== ev))
                      }
                    />
                    <span className="font-mono">{ev}</span>
                  </label>
                ))}
              </div>
            </div>
            <button type="submit" className="btn-primary text-xs">
              <Plus size={14} /> Add webhook
            </button>
          </form>

          <div className="space-y-3">
            {webhooks.length === 0 && <p className="text-sm text-zinc-500">No webhooks configured yet.</p>}
            {webhooks.map((w) => (
              <div key={w.id} className="card p-4 space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-sm text-zinc-100">{w.name}</span>
                  <span className="rounded bg-surface-overlay px-2 py-0.5 text-[10px] uppercase text-zinc-300">{w.format}</span>
                  {w.events.map((ev: string) => (
                    <span key={ev} className="rounded bg-accent/15 px-1.5 py-0.5 font-mono text-[10px] text-accent">{ev}</span>
                  ))}
                  <div className="ml-auto flex items-center gap-1.5">
                    <button
                      type="button"
                      className="btn-secondary !py-1 text-xs"
                      disabled={whTesting === w.id}
                      onClick={() => testWebhook(w.id)}
                    >
                      {whTesting === w.id ? <Loader2 size={12} className="animate-spin" /> : <Send size={12} />} Test
                    </button>
                    <button type="button" className="btn-ghost !py-1 text-xs" onClick={() => toggleDeliveries(w.id)}>
                      Logs
                    </button>
                    <button
                      type="button"
                      className="btn-ghost !p-1.5 text-red-400"
                      onClick={async () => {
                        await api.delete(`/webhooks/${w.id}`);
                        setWebhooks(await api.get("/webhooks"));
                      }}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
                <p className="font-mono text-xs text-zinc-400 break-all">{w.url}</p>
                {whDeliveries[w.id] && (
                  <div className="border-t border-surface-border pt-2 space-y-1">
                    {whDeliveries[w.id].length === 0 ? (
                      <p className="text-xs text-zinc-500">No deliveries yet.</p>
                    ) : (
                      whDeliveries[w.id].slice(0, 8).map((d: any) => (
                        <div key={d.id} className="flex items-center gap-2 text-xs font-mono">
                          <span className={d.success ? "text-green-400" : "text-red-400"}>
                            {d.success ? `OK ${d.status_code}` : `ERR ${d.status_code ?? ""}`}
                          </span>
                          <span className="text-zinc-300">{d.event}</span>
                          {d.error && <span className="text-red-300 truncate">{d.error}</span>}
                          <span className="ml-auto text-zinc-500">{new Date(d.created_at * 1000).toLocaleTimeString()}</span>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 3: AUTH PROFILES */}
      {tab === "auth" && (
        <div className="space-y-5">
          <form onSubmit={createAuthProfile} className="card p-5 space-y-4">
            <div>
              <h3 className="text-sm font-semibold text-zinc-200">Create Auth &amp; Session profile</h3>
              <p className="text-xs text-zinc-500">
                Save cookies, custom headers, or Playwright storage_state JSON, then select the profile in Crawl Settings on any page.
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="label">Profile name</label>
                <input className="input" placeholder="GitHub Logged-In" value={apName} onChange={(e) => setApName(e.target.value)} required />
              </div>
              <div>
                <label className="label">Target domain (optional)</label>
                <input className="input font-mono" placeholder="github.com" value={apDomain} onChange={(e) => setApDomain(e.target.value)} />
              </div>
            </div>
            <div className="space-y-2">
              <label className="label">Import cookies.txt (Netscape), Playwright storage_state JSON, or HTTP headers</label>
              <textarea
                className="input min-h-[100px] font-mono text-xs"
                placeholder={'Authorization: Bearer ...\nCookie: session=abc; theme=dark\n\n— or paste Playwright storage_state.json / Netscape cookies.txt'}
                value={apRawImport}
                onChange={(e) => setApRawImport(e.target.value)}
              />
              <div className="flex items-center gap-2">
                <button type="button" className="btn-secondary text-xs" onClick={parseAuthImport} disabled={!apRawImport.trim()}>
                  <Upload size={13} /> Parse &amp; preview
                </button>
                {apImportMsg && <span className="text-xs text-green-400">{apImportMsg}</span>}
              </div>
            </div>
            <button type="submit" className="btn-primary text-xs" disabled={!apName.trim()}>
              <Plus size={14} /> Save auth profile
            </button>
          </form>

          <div className="space-y-2.5">
            {authProfiles.length === 0 && <p className="text-sm text-zinc-500">No auth profiles saved yet.</p>}
            {authProfiles.map((ap) => (
              <div key={ap.id} className="card p-4 flex flex-wrap items-center gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-sm text-zinc-100">{ap.name}</span>
                    {ap.domain && <span className="font-mono text-xs text-zinc-400">{ap.domain}</span>}
                  </div>
                  <p className="text-xs text-zinc-500 mt-0.5">
                    {(ap.cookies ?? []).length} cookies · {Object.keys(ap.headers ?? {}).length} headers
                    {ap.storage_state ? " · Playwright storage_state" : ""}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn-ghost !p-1.5 text-red-400"
                  onClick={async () => {
                    await api.delete(`/auth-profiles/${ap.id}`);
                    setAuthProfiles(await api.get("/auth-profiles"));
                  }}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 4: API KEYS & MCP */}
      {tab === "mcp" && (
        <div className="space-y-5">
          <div className="card p-5 space-y-4">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h3 className="text-sm font-semibold text-zinc-200 flex items-center gap-1.5">
                  <Shield size={15} className="text-accent" /> API key authentication
                </h3>
                <p className="text-xs text-zinc-500 mt-0.5">
                  Generate keys for external scripts and MCP agents. Optionally enforce keys on all /api and /mcp requests.
                </p>
              </div>
              <label className="flex items-center gap-2 text-xs text-zinc-200 shrink-0">
                <input
                  type="checkbox"
                  checked={!!form.require_api_key}
                  onChange={(e) => {
                    const next = e.target.checked;
                    setForm({ ...form, require_api_key: next });
                    save({ require_api_key: next });
                  }}
                />
                Require API key
              </label>
            </div>

            <form onSubmit={createApiKey} className="flex gap-2">
              <input
                className="input flex-1"
                placeholder="Key name (e.g. Claude Desktop MCP)"
                value={newKeyName}
                onChange={(e) => setNewKeyName(e.target.value)}
                required
              />
              <button type="submit" className="btn-primary text-xs shrink-0">
                <Plus size={14} /> Generate key
              </button>
            </form>

            {createdKey && (
              <div className="rounded-lg border border-green-900 bg-green-950/40 p-3 space-y-1.5">
                <p className="text-xs font-semibold text-green-300">Copy your new API key now — it will not be shown again:</p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 break-all font-mono text-xs text-zinc-100">{createdKey}</code>
                  <button
                    type="button"
                    className="btn-secondary !py-1 text-xs"
                    onClick={() => navigator.clipboard.writeText(createdKey)}
                  >
                    <Copy size={12} /> Copy
                  </button>
                  <button
                    type="button"
                    className="btn-secondary !py-1 text-xs"
                    onClick={() => {
                      localStorage.setItem("c4ai:api_key", createdKey);
                      setLocalBrowserKey(createdKey);
                    }}
                  >
                    Use in this browser
                  </button>
                </div>
              </div>
            )}

            <div className="space-y-1.5">
              {apiKeys.length === 0 && <p className="text-xs text-zinc-500">No API keys created yet.</p>}
              {apiKeys.map((k) => (
                <div key={k.id} className="flex items-center gap-3 rounded-lg border border-surface-border px-3 py-2 text-xs">
                  <span className="font-semibold text-zinc-200">{k.name}</span>
                  <code className="font-mono text-zinc-400">{k.key_prefix}…</code>
                  <span className="text-zinc-500 ml-auto">
                    {k.last_used_at ? `Last used ${new Date(k.last_used_at * 1000).toLocaleDateString()}` : "Never used"}
                  </span>
                  <button
                    type="button"
                    className="btn-ghost !p-1 text-red-400"
                    onClick={async () => {
                      await api.delete(`/keys/${k.id}`);
                      setApiKeys(await api.get("/keys"));
                    }}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              ))}
            </div>

            <div className="border-t border-surface-border pt-3 space-y-1.5">
              <label className="label">Browser session API key (stored in localStorage when Require API key is enabled)</label>
              <div className="flex gap-2">
                <input
                  type="password"
                  className="input font-mono text-xs"
                  placeholder="c4ai_…"
                  value={localBrowserKey}
                  onChange={(e) => setLocalBrowserKey(e.target.value)}
                />
                <button
                  type="button"
                  className="btn-secondary text-xs shrink-0"
                  onClick={() => {
                    if (localBrowserKey.trim()) localStorage.setItem("c4ai:api_key", localBrowserKey.trim());
                    else localStorage.removeItem("c4ai:api_key");
                  }}
                >
                  Save locally
                </button>
              </div>
            </div>
          </div>

          <div className="card p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-zinc-200">Built-in MCP Server</h3>
                <p className="text-xs text-zinc-500">
                  Connect Claude Desktop, Cursor, or any MCP client directly to <code className="text-zinc-300">{origin}/mcp</code>.
                </p>
              </div>
              <button
                type="button"
                className="btn-secondary !py-1 text-xs"
                onClick={async () => {
                  await navigator.clipboard.writeText(mcpConfigSnippet);
                  setCopiedMcp(true);
                  setTimeout(() => setCopiedMcp(false), 1500);
                }}
              >
                {copiedMcp ? <Check size={12} className="text-green-400" /> : <Copy size={12} />}
                {copiedMcp ? "Copied" : "Copy MCP JSON"}
              </button>
            </div>
            <pre className="overflow-auto rounded-lg bg-zinc-950/80 p-3 font-mono text-xs text-zinc-200">
              <code>{mcpConfigSnippet}</code>
            </pre>
            <p className="text-xs text-zinc-500">
              Exposed tools: <code className="text-zinc-300">scrape_url</code>, <code className="text-zinc-300">start_deep_crawl</code>,{" "}
              <code className="text-zinc-300">search_crawls</code>, <code className="text-zinc-300">list_jobs</code>,{" "}
              <code className="text-zinc-300">get_job_results</code>, <code className="text-zinc-300">list_schemas</code>,{" "}
              <code className="text-zinc-300">run_extraction_test</code>.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
