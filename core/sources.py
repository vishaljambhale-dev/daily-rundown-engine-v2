"""Fetch headlines published inside the news window, from the sources in config.

Route per source:
1. its own RSS feeds (`feeds`), read in parallel;
2. Google News limited to its site, used when it has no feeds, when every feed
   failed, or when the feeds do not reach back to the window start (feeds only
   hold their latest items). Google News calls run two at a time and retry on
   HTTP 429 (too many requests).
Then: exact cut by publish time (IST), drop links sent recently, skip video/live
items, and group identical stories into one row under the preferred source.
Every drop is counted; one failing source never stops the fetch.
"""
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests

from .cleaning import canonical_url, normalize_ws, similarity
from .scrape import HEADERS

ATOM = "{http://www.w3.org/2005/Atom}"
STOPWORDS = set("""a an and are as at be by for from has have in is it its of on or says said
that the this to was were will with after amid over into than up down new""".split())


# ------------------------------------------------------------------ parsing
def parse_feed(xml_text: str, feed_name: str) -> list[dict]:
    root = ET.fromstring(xml_text.lstrip("﻿").strip())
    out = []
    for item in root.iter("item"):                        # RSS 2.0
        title = normalize_ws(item.findtext("title") or "")
        src = item.find("source")
        source = normalize_ws(src.text) if src is not None and src.text else feed_name
        if src is not None and src.text and title.endswith(f" - {src.text.strip()}"):
            title = title[: -len(src.text.strip()) - 3].strip()  # Google News appends " - Publisher"
        out.append({"title": title, "url": (item.findtext("link") or "").strip(),
                    "outlet": source, "published": _parse_date(item.findtext("pubDate"))})
    for entry in root.iter(f"{ATOM}entry"):                # Atom
        link = entry.find(f"{ATOM}link")
        out.append({"title": normalize_ws(entry.findtext(f"{ATOM}title") or ""),
                    "url": (link.get("href") if link is not None else "") or "",
                    "outlet": feed_name,
                    "published": _parse_date(entry.findtext(f"{ATOM}published")
                                             or entry.findtext(f"{ATOM}updated"))})
    return [x for x in out if x["title"] and x["url"]]


def _parse_date(text):
    if not text:
        return None
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


def score(title: str, triggers: dict, fno_symbol: str, fno_bonus: int) -> tuple[int, list[str]]:
    hits = [t for t in triggers if re.search(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])", title, re.I)]
    total = sum(int(triggers[t]) for t in hits) + (fno_bonus if fno_symbol else 0)
    return total, hits


# ------------------------------------------------------------------ grouping
def story_tokens(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", title.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in STOPWORDS}


def same_story(a: str, b: str, threshold: float) -> bool:
    """Strict: only clearly identical stories (reworded titles of one report)."""
    if similarity(a, b) >= 0.82:
        return True
    ta, tb = story_tokens(a), story_tokens(b)
    shared = ta & tb
    return len(shared) >= 4 and len(shared) / len(ta | tb) >= threshold


def group_stories(cands: list[dict], priority: list[str], threshold: float) -> list[dict]:
    """Union identical stories; the preferred source leads, others go in `versions`."""
    parent = list(range(len(cands)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            if find(i) != find(j) and same_story(cands[i]["title"], cands[j]["title"], threshold):
                parent[find(j)] = find(i)
    rank = {name: n for n, name in enumerate(priority)}
    groups: dict[int, list[dict]] = {}
    for i, c in enumerate(cands):
        groups.setdefault(find(i), []).append(c)
    out = []
    for members in groups.values():
        members.sort(key=lambda c: (rank.get(c["source"], len(rank)), c["published_ist"] or "9"))
        lead = dict(members[0])
        lead["versions"] = [{k: m[k] for k in ("title", "source", "url", "published_ist", "paywalled")}
                            for m in members[1:]]
        lead["score"] = max(m["score"] for m in members)
        out.append(lead)
    return out


# ------------------------------------------------------------------ fetching
def google_news_url(cfg, site: str, start: datetime, end: datetime, terms: str = "") -> str:
    """Google News 'after:'/'before:' work on whole days, so pad by a day; the exact cut is done later."""
    after = (start - timedelta(days=1)).date().isoformat()
    before = (end + timedelta(days=1)).date().isoformat()
    q = f"site:{site} after:{after} before:{before}" + (f" {terms}" if terms else "")
    return cfg["fetch"]["google_news_base"].format(query=quote_plus(q))


def _get(fetch, url, retries=(0,), sleep=time.sleep):
    last = None
    for wait in retries:
        if wait:
            sleep(wait)
        resp = fetch(url)
        if getattr(resp, "status_code", 200) == 429:
            last = resp
            continue
        resp.raise_for_status()
        return resp
    last.raise_for_status()
    raise RuntimeError("HTTP 429")


def _plain(exc: Exception) -> str:
    text = str(exc)
    if "429" in text:
        return "too many requests (rate limited), even after retrying"
    m = re.search(r"\b(4\d\d|5\d\d)\b", text)
    if m:
        return f"the site answered with error {m.group(1)}"
    if isinstance(exc, ET.ParseError):
        return "the feed could not be read"
    return exc.__class__.__name__.replace("Error", " error").strip().lower()


def fetch_candidates(cfg, start: datetime, end: datetime, recent: set[str], matcher=None,
                     fetch=None, sleep=time.sleep, assess=None) -> dict:
    """assess(list_of_candidates) -> {reason: count} marks noise with c["hidden"];
    hidden and visible headlines are grouped separately so noise never leads a story."""
    f = cfg["fetch"]
    fetch = fetch or (lambda url: requests.get(url, headers=HEADERS, timeout=20))
    sources = f["sources"]
    feed_jobs = [(s, u) for s in sources for u in s.get("feeds", [])]

    def read_feed(job):
        s, url = job
        try:
            return s, parse_feed(_get(fetch, url).text, s["name"]), None
        except Exception as exc:
            return s, [], _plain(exc)

    with ThreadPoolExecutor(max_workers=6) as pool:
        feed_results = list(pool.map(read_feed, feed_jobs))

    by_source = {s["name"]: {"items": [], "feeds_ok": 0, "feeds_failed": 0, "feed_errors": []} for s in sources}
    for s, items, err in feed_results:
        b = by_source[s["name"]]
        b["items"] += items
        if err:
            b["feeds_failed"] += 1
            b["feed_errors"].append(err)
        else:
            b["feeds_ok"] += 1

    def needs_google(s):
        if s.get("google_news") is False:
            return False
        b = by_source[s["name"]]
        if not s.get("feeds") or not b["feeds_ok"]:
            return True
        times = [datetime.fromisoformat(x["published"]) for x in b["items"] if x["published"]]
        return not times or min(times) > start      # feeds do not reach back to the window start

    retries = tuple(int(x) for x in f.get("retry_seconds", [0, 3, 8]))

    def read_google(s):
        try:
            url = google_news_url(cfg, s["site"], start, end, s.get("terms", ""))
            return s, parse_feed(_get(fetch, url, retries, sleep).text, s["name"]), None
        except Exception as exc:
            return s, [], _plain(exc)

    google = [s for s in sources if needs_google(s)]
    with ThreadPoolExecutor(max_workers=int(f.get("google_news_parallel", 2))) as pool:
        google_results = list(pool.map(read_google, google))

    report, errors = [], []
    for s in sources:
        b = by_source[s["name"]]
        route = "Own feed" if s.get("feeds") and b["feeds_ok"] else ""
        g = next((r for r in google_results if r[0] is s), None)
        if g and not g[2]:
            b["items"] += g[1]
            route = f"{route} + Google News" if route else "Google News"
        elif g:
            errors.append({"source": s["name"], "route": "Google News", "reason": g[2]})
        if b["feeds_failed"] and not b["feeds_ok"]:
            errors.append({"source": s["name"], "route": "Own feed", "reason": b["feed_errors"][0]})
        report.append({"source": s["name"], "group": s["group"], "route": route or "Failed", "read": len(b["items"])})

    tz = start.tzinfo
    skip = [p.lower() for p in f.get("skip_prefixes", [])]
    triggers, bonus = f["triggers"], int(f["fno_bonus"])
    counts = {"sources": len(sources), "sources_failed": sum(1 for r in report if r["route"] == "Failed"),
              "read": sum(r["read"] for r in report), "outside_window": 0, "no_time": 0,
              "duplicate_link": 0, "sent_recently": 0, "video_or_live": 0}
    seen, kept = set(), []
    for s in sources:
        for x in by_source[s["name"]]["items"]:
            if x["published"]:
                published = datetime.fromisoformat(x["published"]).astimezone(tz)
                if not (start <= published < end):
                    counts["outside_window"] += 1
                    continue
            else:
                counts["no_time"] += 1          # kept: cannot be placed, so you decide
                published = None
            key = canonical_url(x["url"])
            if key in seen:
                counts["duplicate_link"] += 1
                continue
            seen.add(key)
            if x["url"] in recent:
                counts["sent_recently"] += 1
                continue
            if any(x["title"].lower().startswith(p) for p in skip):
                counts["video_or_live"] += 1
                continue
            sym = matcher.match(x["title"]) if matcher else ""
            sc, hits = score(x["title"], triggers, sym, bonus)
            kept.append({"title": x["title"], "url": x["url"], "source": s["name"], "group": s["group"],
                         "paywalled": bool(s.get("paywalled")),
                         "published_ist": published.isoformat(timespec="minutes") if published else "",
                         "fno_symbol": sym, "score": sc, "matched": hits})

    counts["in_window"] = len(kept)
    hidden_by_reason = assess(kept) if assess else {}
    prio, thr = f.get("priority", []), float(f.get("same_story_threshold", 0.6))
    grouped = (group_stories([k for k in kept if not k.get("hidden")], prio, thr)
               + group_stories([k for k in kept if k.get("hidden")], prio, thr))
    grouped.sort(key=lambda k: k["published_ist"], reverse=True)   # newest first within a score
    grouped.sort(key=lambda k: -k["score"])
    counts["stories"] = sum(1 for g in grouped if not g.get("hidden"))
    counts["hidden"] = sum(1 for g in grouped if g.get("hidden"))
    counts["grouped_away"] = len(kept) - len(grouped)
    return {"window_start": start.isoformat(timespec="minutes"), "window_end": end.isoformat(timespec="minutes"),
            "counts": counts, "hidden_by_reason": hidden_by_reason, "sources_report": report,
            "errors": errors, "candidates": grouped}
