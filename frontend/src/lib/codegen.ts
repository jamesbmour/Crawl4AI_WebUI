/** Generate copy-ready Python (crawl4ai), cURL, and TypeScript snippets from crawl configs. */

import { prune } from "./api";
import type { CrawlConfig, CrawlMode } from "./config";

export interface CodegenInput {
  mode: CrawlMode;
  url?: string;
  urls?: string[];
  config: CrawlConfig;
  dispatcher?: Record<string, unknown>;
  deep?: Record<string, unknown>;
}

function pyVal(val: unknown, indent = 0): string {
  if (val === null || val === undefined) return "None";
  if (typeof val === "boolean") return val ? "True" : "False";
  if (typeof val === "number") return String(val);
  if (typeof val === "string") return JSON.stringify(val);
  const pad = " ".repeat(indent);
  const inner = " ".repeat(indent + 4);
  if (Array.isArray(val)) {
    if (val.length === 0) return "[]";
    if (val.every((v) => typeof v !== "object" || v === null)) {
      return `[${val.map((v) => pyVal(v)).join(", ")}]`;
    }
    return `[\n${val.map((v) => `${inner}${pyVal(v, indent + 4)}`).join(",\n")}\n${pad}]`;
  }
  const entries = Object.entries(val as Record<string, unknown>).filter(([, v]) => v !== undefined && v !== null);
  if (entries.length === 0) return "{}";
  return `{\n${entries.map(([k, v]) => `${inner}${JSON.stringify(k)}: ${pyVal(v, indent + 4)}`).join(",\n")}\n${pad}}`;
}

export function generatePython(input: CodegenInput): string {
  const cfg = (prune(input.config) ?? {}) as Record<string, any>;
  const browser = cfg.browser ?? {};
  const page = cfg.page ?? {};
  const content = cfg.content ?? {};
  const markdown = cfg.markdown ?? {};
  const capture = cfg.capture ?? {};
  const extraction = cfg.extraction ?? {};

  const imports = new Set<string>(["AsyncWebCrawler", "BrowserConfig", "CrawlerRunConfig"]);
  const extraImports: string[] = [];

  // BrowserConfig kwargs
  const browserArgs: string[] = [];
  for (const [k, v] of Object.entries(browser)) {
    if (k === "auth_profile_id" || k.startsWith("proxy_")) continue;
    browserArgs.push(`    ${k}=${pyVal(v, 4)},`);
  }
  if (browser.proxy_server) {
    const proxy: Record<string, unknown> = { server: browser.proxy_server };
    if (browser.proxy_username) proxy.username = browser.proxy_username;
    if (browser.proxy_password) proxy.password = browser.proxy_password;
    browserArgs.push(`    proxy_config=${pyVal(proxy, 4)},`);
  }

  // CrawlerRunConfig kwargs
  const runArgs: string[] = [];
  for (const [k, v] of Object.entries({ ...page, ...content, ...capture })) {
    if (k === "cache_mode") {
      imports.add("CacheMode");
      runArgs.push(`    cache_mode=CacheMode.${String(v).toUpperCase()},`);
    } else if (k === "virtual_scroll" || k.startsWith("geolocation_")) {
      continue;
    } else {
      runArgs.push(`    ${k}=${pyVal(v, 4)},`);
    }
  }

  // Markdown generator
  const setupLines: string[] = [];
  if (markdown.content_filter && markdown.content_filter !== "none") {
    imports.add("DefaultMarkdownGenerator");
    if (markdown.content_filter === "pruning") {
      imports.add("PruningContentFilter");
      setupLines.push(
        `md_filter = PruningContentFilter(threshold=${markdown.pruning_threshold ?? 0.48})`
      );
    } else if (markdown.content_filter === "bm25") {
      imports.add("BM25ContentFilter");
      setupLines.push(
        `md_filter = BM25ContentFilter(user_query=${JSON.stringify(markdown.bm25_query ?? "")})`
      );
    }
    setupLines.push("md_generator = DefaultMarkdownGenerator(content_filter=md_filter)");
    runArgs.push("    markdown_generator=md_generator,");
  }

  // Extraction strategy
  if (extraction.type === "css" && extraction.schema) {
    imports.add("JsonCssExtractionStrategy");
    setupLines.push(`extraction_strategy = JsonCssExtractionStrategy(${pyVal(extraction.schema)})`);
    runArgs.push("    extraction_strategy=extraction_strategy,");
  } else if (extraction.type === "xpath" && extraction.schema) {
    imports.add("JsonXPathExtractionStrategy");
    setupLines.push(`extraction_strategy = JsonXPathExtractionStrategy(${pyVal(extraction.schema)})`);
    runArgs.push("    extraction_strategy=extraction_strategy,");
  } else if (extraction.type === "regex") {
    imports.add("RegexExtractionStrategy");
    const parts: string[] = [];
    if (extraction.regex_custom) parts.push(`custom=${pyVal(extraction.regex_custom)}`);
    setupLines.push(`extraction_strategy = RegexExtractionStrategy(${parts.join(", ")})`);
    runArgs.push("    extraction_strategy=extraction_strategy,");
  }

  // Deep crawl strategy
  if (input.mode === "deep") {
    const deep = input.deep ?? {};
    const stratMap: Record<string, string> = {
      bfs: "BFSDeepCrawlStrategy",
      dfs: "DFSDeepCrawlStrategy",
      best_first: "BestFirstCrawlingStrategy",
    };
    const cls = stratMap[String(deep.strategy ?? "bfs")] ?? "BFSDeepCrawlStrategy";
    extraImports.push(`from crawl4ai.deep_crawling import ${cls}`);
    const dArgs = [`max_depth=${deep.max_depth ?? 2}`, `include_external=${pyVal(Boolean(deep.include_external))}`];
    if (deep.max_pages) dArgs.push(`max_pages=${deep.max_pages}`);
    setupLines.push(`deep_strategy = ${cls}(${dArgs.join(", ")})`);
    runArgs.push("    deep_crawl_strategy=deep_strategy,");
    runArgs.push("    stream=True,");
  }

  if (input.mode === "batch") {
    const disp = input.dispatcher ?? {};
    const dispCls = disp.type === "semaphore" ? "SemaphoreDispatcher" : "MemoryAdaptiveDispatcher";
    extraImports.push(`from crawl4ai.async_dispatcher import ${dispCls}`);
    setupLines.push(`dispatcher = ${dispCls}()`);
    runArgs.push("    stream=True,");
  }

  const header = [
    "import asyncio",
    `from crawl4ai import ${[...imports].sort().join(", ")}`,
    ...extraImports,
    "",
    "async def main():",
  ];

  const body: string[] = [];
  for (const line of setupLines) body.push(`    ${line}`);
  body.push(
    browserArgs.length
      ? `    browser_cfg = BrowserConfig(\n${browserArgs.map((l) => `    ${l}`).join("\n")}\n    )`
      : "    browser_cfg = BrowserConfig()"
  );
  body.push(
    runArgs.length
      ? `    run_cfg = CrawlerRunConfig(\n${runArgs.map((l) => `    ${l}`).join("\n")}\n    )`
      : "    run_cfg = CrawlerRunConfig()"
  );
  body.push("");
  body.push("    async with AsyncWebCrawler(config=browser_cfg) as crawler:");

  if (input.mode === "scrape") {
    body.push(`        result = await crawler.arun(${JSON.stringify(input.url || "https://example.com")}, config=run_cfg)`);
    body.push("        print(result.markdown.raw_markdown if result.markdown else result.error_message)");
  } else if (input.mode === "batch") {
    const urls = input.urls?.length ? input.urls : ["https://example.com"];
    body.push(`        urls = ${pyVal(urls, 8)}`);
    body.push("        async for result in await crawler.arun_many(urls, config=run_cfg, dispatcher=dispatcher):");
    body.push('            print(result.url, "OK" if result.success else result.error_message)');
  } else {
    body.push(
      `        async for result in await crawler.arun(${JSON.stringify(input.url || "https://example.com")}, config=run_cfg):`
    );
    body.push('            print(result.url, result.metadata.get("depth"), result.success)');
  }

  body.push("", 'asyncio.run(main())');
  return [...header, ...body].join("\n");
}

function buildApiPayload(input: CodegenInput): { endpoint: string; payload: Record<string, unknown> } {
  const config = prune(input.config) ?? {};
  if (input.mode === "batch") {
    return {
      endpoint: "/api/crawl/batch",
      payload: prune({ urls: input.urls ?? [], config, dispatcher: input.dispatcher }) ?? { urls: [] },
    };
  }
  if (input.mode === "deep") {
    return {
      endpoint: "/api/crawl/deep",
      payload: prune({ url: input.url ?? "", ...(input.deep ?? {}), config }) ?? { url: "" },
    };
  }
  return {
    endpoint: "/api/crawl",
    payload: { url: input.url ?? "", config },
  };
}

export function generateCurl(input: CodegenInput): string {
  const origin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8742";
  const { endpoint, payload } = buildApiPayload(input);
  const body = JSON.stringify(payload, null, 2).replace(/'/g, "'\\''");
  return [
    `# 1. Start the crawl job`,
    `JOB_ID=$(curl -sS -X POST "${origin}${endpoint}" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '${body}' | jq -r '.job_id')`,
    "",
    `# 2. Stream live progress (SSE)`,
    `curl -N "${origin}/api/jobs/\${JOB_ID}/stream"`,
    "",
    `# 3. Fetch full JSON results`,
    `curl -sS "${origin}/api/jobs/\${JOB_ID}/results?full=true" | jq .`,
  ].join("\n");
}

export function generateTypeScript(input: CodegenInput): string {
  const origin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8742";
  const { endpoint, payload } = buildApiPayload(input);
  return [
    `const BASE_URL = ${JSON.stringify(origin)};`,
    "",
    "async function runCrawl() {",
    `  const res = await fetch(\`\${BASE_URL}${endpoint}\`, {`,
    '    method: "POST",',
    '    headers: { "Content-Type": "application/json" },',
    `    body: JSON.stringify(${JSON.stringify(payload, null, 2).replace(/\n/g, "\n    ")}),`,
    "  });",
    "  if (!res.ok) throw new Error(await res.text());",
    "  const { job_id } = await res.json();",
    '  console.log("Started job:", job_id);',
    "",
    "  // Poll until completed (or subscribe to /api/jobs/${job_id}/stream with EventSource)",
    "  while (true) {",
    "    const job = await fetch(`${BASE_URL}/api/jobs/${job_id}`).then((r) => r.json());",
    '    if (["completed", "failed", "cancelled"].includes(job.status)) {',
    "      const results = await fetch(`${BASE_URL}/api/jobs/${job_id}/results?full=true`).then((r) => r.json());",
    "      console.log(job.status, results);",
    "      return results;",
    "    }",
    "    await new Promise((r) => setTimeout(r, 1000));",
    "  }",
    "}",
    "",
    "runCrawl();",
  ].join("\n");
}
