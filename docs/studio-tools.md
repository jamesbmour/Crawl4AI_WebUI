# Studio tools

## From a page to a reusable schema

1. Open **Extraction**. Select a live URL, a stored result or pasted HTML. Choose **Build visually**.
2. Click a field such as a product name. Choose the repeating record container, for example `article.product`. The count shows how many containers match.
3. Enter a field name, choose text or an attribute and click **Add & preview**. Repeat for a price, URL or another field inside the same container. Reusing a field name replaces it.
4. Inspect the generated CSS in Strategy and click **Save to library**. Use the saved schema in a crawl or monitor.

The picker disables scripts, navigation and external resources. Layout may differ from the live site. Attribute extraction runs on the original markup. A live preview and a subsequent test can observe different content on dynamic sites. Stored HTML keeps the input stable.

## Collect multiple pages

**Scrape → Automatic pagination** accepts a limit of 2–50 including the initial page. Next and numbered links produce separate results. The crawler follows same-origin links and stops on repeats. Supply a CSS selector for a specific next link. For a JavaScript Next button that replaces the content, select **JavaScript Next button**. It saves separate results until the next button disappears, is disabled or the page text stops changing. Load More and infinite scroll operate in the browser and return one expanded document. Set the wait per step to allow content to arrive. They stop if text and height stay unchanged. Virtualized lists may remove earlier items from the document.

**Pause** stops in-flight work on batch or deep jobs. Completed result rows and artifacts stay under the same job ID. **Resume crawl** retries unfinished URLs. Deep crawls use the saved links to reconstruct traversal, so order can change. Saved failures stay in history and can be retried separately. Run one server worker with a persistent data directory. After restart, interrupted batch and deep jobs appear as paused in Jobs. Browser sessions are not preserved.

## Analyze and export

Open **Crawl insights** from a job or select up to 20 jobs in the sidebar tool.

- **SEO audit** examines stored HTML. It checks titles, descriptions, duplicates across distinct URLs, H1 counts, skipped heading levels, image alt attributes and links to selected pages with HTTP errors. A score starts at 100 and loses 10 per finding. Pages without usable HTML are unscored. No network requests are made to check links.
- **Duplicates** compares sets of consecutive three-word phrases from Markdown. Pages sharing at least 85% of the union with a representative are grouped. The first representative is kept. Review the groups before excluding duplicates, particularly for product pages with similar descriptions. Use the checkbox in Dataset or a job's Export menu. The latter applies within that job and excludes the combined workflow file from filtered ZIPs.
- **Dataset** combines top-level extracted records. Filter, sort, select columns and edit cells. Excel uses the entire filtered selection, with values stored as literal text. Edits last until the job selection changes or the page closes. Original crawl data stays intact.
- **Quality** reports validity by field on the original records. It checks empty values, inconsistent types and common email and URL formats. A successful page with no rows counts as missing. Check the linked pages for failed selectors. Combine jobs sharing a schema for meaningful rates.
- **Screenshot** on an individual result compares up to 100 other successful captures of its URL. The preview aligns the top left corners and scales large screenshots together. Highlighting uses a pixel difference threshold, so dynamic banners and layout shifts can appear as changes.

## Workflows and alerts

In **Monitors → New monitor**, choose **Workflow**. Enter the sitemap domain, URL pattern, page limit and a saved CSS or XPath schema. An optional case-insensitive filter matches text anywhere in the serialized record. Each run discovers URLs on the specified host, crawls up to 500 pages and writes matching records with source URLs to a JSON Lines file. Open the run in Jobs to download the workflow export. Use **Run now** for an immediate run.

Smart alerts work on scheduled scrapes, batches, deep crawls and workflows. Subscribe a webhook to `rule.matched` in Settings. The first successful result for a URL establishes the baseline. A later run compares with the previous successful page from the same monitor. Keyword and stock alerts check whether a phrase appears in Markdown. Price alerts compare decimal values by record position, accepting optional dollar, euro or pound symbols and comma thousands separators. Use a stable record order. Field alerts compare the named top-level field across records. Generic `content.changed` events are independent.

## API additions

All paths use the `/api` prefix and existing API key settings.

| Method and path | Input or response |
| --- | --- |
| POST `/extraction/preview` | Same source options as `/extraction/test`, with `extraction: {type: "none"}`. Returns inert preview markup. |
| POST `/crawl` | Optional `pagination` object with `mode` (`links`, `button`, `more`, `scroll`), `limit`, `selector` and `wait_ms`. |
| POST `/jobs/{id}/pause` or `/jobs/{id}/resume` | No body. Returns the same job ID. |
| GET `/jobs/{id}/results/{index}/screenshots` | Other captures of the same URL. |
| POST `/insights` | `{"jobs":["job-id"]}` returns pages, groups, records, expected field names and indices of empty pages. |
| POST `/insights/excel` | `{"columns":["Item"],"rows":[["Tea"]]}` returns an XLSX workbook. |
| GET `/jobs/{id}/export.{fmt}?unique=true` | Filtered ZIP, Markdown, JSON Lines or CSV. |

Example body for `POST /api/schedules` using saved CSS schema 1 with a price field.

```json
{
  "name": "Catalog watch",
  "job_type": "batch",
  "interval_minutes": 60,
  "payload": {
    "urls": [],
    "workflow": {"domain": "example.com", "pattern": "*products*", "limit": 50, "contains": "chair"},
    "config": {"capture": {"cache_mode": "bypass"}, "extraction": {"type": "css", "schema_id": 1}},
    "alert": {"kind": "price", "value": "price"}
  }
}
```
