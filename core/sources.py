"""Fetch headlines published inside the news window, from the sources in config.

Each source is read through a Google News search limited to its site and the
window's dates, then filtered exactly by publish time (IST). Links sent in the
last few days are dropped, every drop is counted, and one failing source never
stops the fetch. Scores only sort the list; nothing is filtered by score.
"""
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests

from .cleaning import canonical_url, near_duplicates, normalize_ws
from .scrape import HEADERS

ATOM = "{http://www.w3.org/2005/Atom}"


def parse_feed(xml_text: str, feed_name: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):                        # RSS 2.0
        title = normalize_ws(item.findtext("title") or "")
        src = item.find("source")
        source = normalize_ws(src.text) if src is not None and src.text else feed_name
        if src is not None and src.text and title.endswith(f" - {src.text.strip()}"):
            title = title[: -len(src.text.strip()) - 3].strip()  # Google News appends " - Publisher"
        out.append({"title": title, "url": (item.findtext("link") or "").strip(),
                    "source": source, "published": _parse_date(item.findtext("pubDate"))})
    for entry in root.iter(f"{ATOM}entry"):                # Atom
        link = entry.find(f"{ATOM}link")
        out.append({"title": normalize_ws(entry.findtext(f"{ATOM}title") or ""),
                    "url": (link.get("href") if link is not None else "") or "",
                    "source": feed_name,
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
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


def score(title: str, triggers: dict, fno_symbol: str, fno_bonus: int) -> tuple[int, list[str]]:
    hits = [t for t in triggers if re.search(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])", title, re.I)]
    total = sum(int(triggers[t]) for t in hits) + (fno_bonus if fno_symbol else 0)
    return total, hits


def source_requests(cfg, start: datetime, end: datetime) -> list[dict]:
    """One request per source. Google News 'after:'/'before:' work on whole
    days, so the dates are padded by a day and the exact cut is done later."""
    f = cfg["fetch"]
    after = (start - timedelta(days=1)).date().isoformat()
    before = (end + timedelta(days=1)).date().isoformat()
    out = []
    for s in f["sources"]:
        q = f"site:{s['site']} after:{after} before:{before}"
        if s.get("terms"):
            q += f" {s['terms']}"
        out.append({**s, "url": f["google_news_base"].format(query=quote_plus(q))})
    return out


def fetch_candidates(cfg, start: datetime, end: datetime, recent: set[str], matcher=None,
                     fetch=None, workers: int = 8) -> dict:
    fetch = fetch or (lambda url: requests.get(url, headers=HEADERS, timeout=20))
    reqs = source_requests(cfg, start, end)

    def one(r):
        try:
            resp = fetch(r["url"])
            resp.raise_for_status()
            return r, parse_feed(resp.text, r["name"]), None
        except Exception as exc:  # reported, never fatal
            return r, [], f"{r['name']}: {exc.__class__.__name__}: {str(exc)[:150]}"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, reqs))

    tz = start.tzinfo
    raw, errors, per_source = [], [], {}
    for r, items, err in results:
        if err:
            errors.append(err)
        per_source[r["name"]] = len(items)
        raw += [{**x, "group": r["group"], "paywalled": bool(r.get("paywalled")), "feed": r["name"]} for x in items]

    counts = {"sources": len(reqs), "sources_failed": len(errors), "read": len(raw),
              "outside_window": 0, "no_time": 0, "duplicate_link": 0, "sent_recently": 0}
    seen, kept = set(), []
    triggers, bonus = cfg["fetch"]["triggers"], int(cfg["fetch"]["fno_bonus"])
    for x in raw:
        if not x["published"]:
            counts["no_time"] += 1        # kept: cannot be placed, so you decide
            published = None
        else:
            published = datetime.fromisoformat(x["published"]).astimezone(tz)
            if not (start <= published < end):
                counts["outside_window"] += 1
                continue
        key = canonical_url(x["url"])
        if key in seen:
            counts["duplicate_link"] += 1
            continue
        seen.add(key)
        if x["url"] in recent:
            counts["sent_recently"] += 1
            continue
        sym = matcher.match(x["title"]) if matcher else ""
        s, hits = score(x["title"], triggers, sym, bonus)
        kept.append({**x, "published_ist": published.isoformat(timespec="minutes") if published else "",
                     "fno_symbol": sym, "score": s, "matched": hits})

    for i, j, _r in near_duplicates([k["title"] for k in kept], float(cfg["cleaning"]["near_duplicate_threshold"])):
        kept[j].setdefault("similar_to", kept[i]["title"])
    kept.sort(key=lambda k: k["published_ist"], reverse=True)   # newest first within a score
    kept.sort(key=lambda k: -k["score"])
    counts["kept"] = len(kept)
    return {"window_start": start.isoformat(timespec="minutes"), "window_end": end.isoformat(timespec="minutes"),
            "counts": counts, "per_source": per_source, "errors": errors, "candidates": kept}
