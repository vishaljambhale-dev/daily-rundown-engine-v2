"""Early-morning candidate collector (run by GitHub Actions).

Reads RSS feeds (publisher feeds + Google News searches), keeps items from the
look-back window, drops links already sent, scores them by trigger terms, and
writes data/candidates/<date>.json on the data branch. Nothing is filtered by
score: the score only sorts the list you pick from in the app.

Usage: python -m collector.collect --data-dir <path to data branch>/data [--date YYYY-MM-DD]
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.cleaning import canonical_url, near_duplicates, normalize_ws  # noqa: E402
from core.config import load_config  # noqa: E402
from core.fno import FnoMatcher, parse_aliases_csv, parse_fno_csv  # noqa: E402
from core.records import read_csv, recent_urls  # noqa: E402
from core.scrape import HEADERS  # noqa: E402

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


def lookback_hours(day: date, cfg) -> int:
    c = cfg["collector"]
    return int(c["monday_lookback_hours"] if day.weekday() == 0 else c["lookback_hours"])


def score(title: str, triggers: dict, fno_symbol: str, fno_bonus: int) -> tuple[int, list[str]]:
    hits = [t for t in triggers if re.search(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])", title, re.I)]
    total = sum(int(triggers[t]) for t in hits) + (fno_bonus if fno_symbol else 0)
    return total, hits


def feed_urls(cfg) -> list[tuple[str, str]]:
    out = [(f["name"], f["url"]) for f in cfg["collector"].get("feeds", [])]
    gn = cfg["collector"]["google_news"]
    out += [(f"Google News: {q}", gn["base"].format(query=quote_plus(q))) for q in gn["queries"]]
    return out


def collect(cfg, data_dir: Path, day: date, now: datetime, fetch=None) -> dict:
    fetch = fetch or (lambda url: requests.get(url, headers=HEADERS, timeout=20))
    history = read_csv(_read(data_dir / "history.csv"))
    recent = recent_urls(history, day, int(cfg["app"]["recent_days_for_repeat_check"]))
    fno_text = _read(data_dir / "fno_symbols.csv")
    matcher = FnoMatcher(parse_fno_csv(fno_text), parse_aliases_csv(_read(data_dir / "company_aliases.csv"))) \
        if fno_text else None
    since = now - timedelta(hours=lookback_hours(day, cfg))

    raw, errors = [], []
    for name, url in feed_urls(cfg):
        try:
            resp = fetch(url)
            resp.raise_for_status()
            raw += parse_feed(resp.text, name)
        except Exception as exc:  # one bad feed must not stop the run; it is reported
            errors.append(f"{name}: {exc.__class__.__name__}: {str(exc)[:150]}")

    seen, kept, dropped = set(), [], {"old": 0, "duplicate_link": 0, "sent_recently": 0}
    for x in raw:
        if x["published"] and datetime.fromisoformat(x["published"]) < since:
            dropped["old"] += 1
            continue
        key = canonical_url(x["url"])
        if key in seen:
            dropped["duplicate_link"] += 1
            continue
        seen.add(key)
        if x["url"] in recent:
            dropped["sent_recently"] += 1
            continue
        sym = matcher.match(x["title"]) if matcher else ""
        s, hits = score(x["title"], cfg["collector"]["triggers"], sym, int(cfg["collector"]["scoring"]["fno_bonus"]))
        kept.append({**x, "fno_symbol": sym, "score": s, "matched": hits,
                     "via": "google_news" if "news.google.com" in x["url"] else "feed"})

    for i, j, r in near_duplicates([k["title"] for k in kept], float(cfg["cleaning"]["near_duplicate_threshold"])):
        kept[j].setdefault("similar_to", kept[i]["title"])
    kept.sort(key=lambda k: k["published"] or "", reverse=True)   # newest first within a score
    kept.sort(key=lambda k: -k["score"])
    return {"date": day.isoformat(), "generated_at": now.isoformat(timespec="seconds"),
            "window_start": since.isoformat(timespec="seconds"),
            "counts": {"fetched": len(raw), "kept": len(kept), **dropped},
            "feed_errors": errors, "candidates": kept}


def _read(path: Path):
    return path.read_text(encoding="utf-8") if path.exists() else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--date")
    args = ap.parse_args(argv)
    cfg = load_config()
    tz = ZoneInfo(cfg["app"]["timezone"])
    now = datetime.now(tz)
    day = date.fromisoformat(args.date) if args.date else now.date()
    data_dir = Path(args.data_dir)
    result = collect(cfg, data_dir, day, now)
    out = data_dir / "candidates" / f"{day.isoformat()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["counts"]), f"feed_errors={len(result['feed_errors'])}")
    for e in result["feed_errors"]:
        print("feed error:", e)


if __name__ == "__main__":
    main()
