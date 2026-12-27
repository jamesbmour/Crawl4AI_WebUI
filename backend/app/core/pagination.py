"""Bounded same-origin link traversal and in-page expansion."""

import json
import re
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup


def next_url(html, current, origin, options, number, seen):
    doc = BeautifulSoup(html or "", "html.parser")
    if options.selector:
        links = doc.select(options.selector)
    else:
        anchors = doc.select("a[href]")
        links = doc.select('a[rel~="next"], link[rel~="next"]')
        for a in anchors:
            label = (a.get("aria-label") or a.get_text(strip=True)).strip()
            if re.fullmatch(r"next(?: page)?[ >»›→]*|[>»›→]+", label, re.IGNORECASE):
                links.append(a)
        links.extend(a for a in anchors if a.get_text(strip=True) == str(number + 1))
    root = urlsplit(origin)
    for link in links:
        href = link.get("href")
        if not href or href.startswith("#"):
            continue
        target = urldefrag(urljoin(current, href))[0]
        parsed = urlsplit(target)
        if (
            parsed.scheme in ("http", "https")
            and (parsed.scheme, parsed.netloc) == (root.scheme, root.netloc)
            and target not in seen
        ):
            return target
    return None


def expand_script(options):
    return (
        f"const opts = {json.dumps(options.model_dump())};"
        + r"""
    for (let step = 1; step < opts.limit; step++) {
        const before = document.body.innerText;
        const height = document.body.scrollHeight;
        if (opts.mode === 'more') {
            const button = opts.selector ? document.querySelector(opts.selector) :
                [...document.querySelectorAll('button, [role=button], a')].find(el =>
                    el.getClientRects().length && /^(load|show|view) more\b/i.test(el.innerText.trim()));
            if (!button || button.disabled || button.getAttribute('aria-disabled') === 'true') break;
            button.click();
        } else {
            window.scrollTo(0, document.body.scrollHeight);
        }
        await new Promise(resolve => setTimeout(resolve, opts.wait_ms));
        if (document.body.innerText === before && document.body.scrollHeight === height) break;
    }
    """
    )


async def button_pages(crawler, config, url, options, job_id):
    """Keep a single tab for JavaScript pagers that replace the current results."""
    import asyncio

    from crawl4ai import CacheMode

    from .crawl_attempts import RetryingCrawler

    session = f"studio-pages-{job_id}"
    config.session_id = session
    config.cache_mode = CacheMode.BYPASS
    manager = crawler.crawler_strategy.browser_manager
    try:
        for step in range(options.limit):
            if step:
                page = manager.sessions[session][1]
                button = (
                    page.locator(options.selector)
                    if options.selector
                    else page.get_by_role(
                        "button", name=re.compile(r"^next(?: page)?[ >»›→]*$", re.IGNORECASE)
                    )
                ).first
                if not await button.is_visible() or not await button.is_enabled():
                    break
                before = await page.locator("body").inner_text()
                await button.click(timeout=5000)
                await asyncio.sleep(options.wait_ms / 1000)
                if before == await page.locator("body").inner_text():
                    break
                config.js_only = True
                config.js_code = None
                url = page.url
            yield await RetryingCrawler(crawler).arun(url, config=config)
    finally:
        # Crawl4AI 0.7 kill_session also closes other tabs sharing the context.
        owned = manager.sessions.pop(session, None)
        if owned:
            await owned[1].close()
