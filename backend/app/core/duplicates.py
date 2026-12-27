"""Identify similar pages in saved Markdown without modifying the original crawl."""

from collections import Counter, defaultdict


def page_text(page):
    return (page.get("markdown") or "").strip() if page.get("success") else ""


def unique_pages(results):
    groups = duplicate_groups([page_text(page) for page in results])
    excluded = {match["page"] for group in groups for match in group["matches"]}
    return [page for i, page in enumerate(results) if i not in excluded]


def duplicate_groups(texts):
    """Use 3-word shingle Jaccard similarity, comparing only sharing candidates."""
    groups = []
    postings = defaultdict(list)
    for i, text in enumerate(texts):
        words = text.casefold().split()
        if not words:
            continue
        shingles = set(zip(words, words[1:], words[2:])) or {tuple(words)}
        counts = Counter(g for word in shingles for g in postings[word])
        for g, shared in counts.most_common():
            group = groups[g]
            ratio = shared / (group["size"] + len(shingles) - shared)
            if ratio >= 0.85:
                group["matches"].append(
                    {"page": i, "similarity": round(100 * ratio, 1), "exact": texts[group["page"]] == text}
                )
                break
        else:
            for word in shingles:
                postings[word].append(len(groups))
            groups.append({"page": i, "size": len(shingles), "matches": []})
    return [g for g in groups if g["matches"]]
