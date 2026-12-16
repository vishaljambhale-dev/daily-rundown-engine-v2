"""Turn pasted / picked URLs into Items: fetch headline, clean, shorten, tag F&O, flag."""
import re

from .cleaning import canonical_url, cfg_suffix_pattern, near_duplicates, strip_suffix
from .fno import FnoMatcher
from .models import Item
from .scrape import fetch_headline
from .shorten import ShortenError, is_tinyurl, shorten

URL_RE = re.compile(r"https?://\S+")


def parse_urls(text: str) -> list[str]:
    """Pull URLs out of pasted text (one per line, or mixed with other text)."""
    seen, out = set(), []
    for u in URL_RE.findall(text or ""):
        u = u.rstrip(").,;'\"")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def looks_cut(headline: str) -> bool:
    """Feeds sometimes shorten long titles and end them with '...' or '…'."""
    return headline.rstrip().endswith(("...", "…"))


def build_items(entries: list[dict], existing: list[Item], cfg, matcher: FnoMatcher | None,
                recent: set[str], session=None, progress=None) -> tuple[list[Item], list[str]]:
    """entries: [{"url":..., "headline": optional, "origin": "pasted"|"candidate"}].

    Returns (new items, skipped messages). Already-present URLs are skipped, and
    every skip is reported.
    """
    pattern = cfg_suffix_pattern(cfg)
    have = {canonical_url(it.source_url) for it in existing} | {it.short_url for it in existing if it.short_url}
    new, skipped = [], []
    for n, entry in enumerate(entries, 1):
        url = entry["url"].strip()
        if canonical_url(url) in have or url in have:
            skipped.append(f"already in list: {url}")
            continue
        have.add(canonical_url(url))
        it = Item(source_url=url, origin=entry.get("origin", "pasted"))
        headline = entry.get("headline") or ""
        if headline and looks_cut(headline):          # feed gave a shortened title: try the article's own
            full, final_url, err = fetch_headline(url, session=session)
            if full and not err and len(strip_suffix(full, pattern)) > len(headline.rstrip(" .…")):
                headline = full
                if final_url and final_url != url:
                    it.source_url = final_url
        if not headline:
            headline, final_url, err = fetch_headline(url, session=session)
            headline = headline or ""
            if err:
                it.add_flag("action_required")
                skipped.append(f"headline not fetched ({err}) – type it in on the Review tab: {url}")
            if final_url and final_url != url:
                it.source_url = final_url
        cleaned = strip_suffix(headline, pattern)
        if cleaned != headline.strip():
            it.add_flag("suffix_removed")
        it.headline = cleaned
        if "news.google.com" in it.source_url:
            it.add_flag("google_news_link")
        try:
            it.short_url = url if is_tinyurl(url) else shorten(it.source_url, session=session)
        except ShortenError as exc:
            it.add_flag("shorten_failed")
            skipped.append(f"{exc}: {url}")
        if it.short_url in recent:
            it.add_flag("sent_recently")
        if matcher and it.headline:
            it.fno_symbol = matcher.match(it.headline)
        new.append(it)
        if progress:
            progress(n, len(entries))
    return new, skipped


def refresh_duplicate_flags(items: list[Item], cfg) -> list[tuple[Item, Item, float]]:
    for it in items:
        it.drop_flag("possible_duplicate")
    heads = [it.headline for it in items]
    pairs = near_duplicates(heads, float(cfg["cleaning"]["near_duplicate_threshold"]))
    out = []
    for i, j, r in pairs:
        items[i].add_flag("possible_duplicate")
        items[j].add_flag("possible_duplicate")
        out.append((items[i], items[j], r))
    return out
