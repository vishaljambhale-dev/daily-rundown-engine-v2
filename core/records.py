"""History, review log and draft files kept on the data branch.

data/history.csv     every finalised headline (same columns as the labelled export)
data/review_log.csv  per headline: what the system proposed vs what was sent
data/drafts/<date>.json  work in progress, so another user can pick it up
"""
import csv
import io
import json
from datetime import date, datetime, timedelta

from .models import Item

HISTORY_COLS = ["date", "email_format", "section", "section_heading", "position", "headline",
                "clean_headline", "url", "flags", "tier", "source_url", "fno_symbol", "prepared_by"]
REVIEW_COLS = ["date", "prepared_by", "finalised_at", "item_id", "headline", "short_url",
               "included", "suggested_section", "final_section", "suggested_tier", "final_tier",
               "suggested_position", "final_position", "section_changed", "order_changed", "flags"]


def read_csv(text: str | None) -> list[dict]:
    if not text:
        return []
    return list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))


def write_csv(rows: list[dict], cols: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore", restval="")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def recent_urls(history: list[dict], today: date, days: int) -> set[str]:
    cutoff = (today - timedelta(days=days)).isoformat()
    return {r["url"] for r in history if r.get("url") and cutoff <= r.get("date", "") < today.isoformat()}


def replace_day(history: list[dict], day: date, new_rows: list[dict]) -> list[dict]:
    """Re-finalising a day replaces that day's rows instead of duplicating them."""
    keep = [r for r in history if r.get("date") != day.isoformat()]
    return keep + new_rows


def history_rows(grouped: dict[str, list[Item]], day: date, headings: dict[str, str], prepared_by: str):
    rows = []
    for sec, its in grouped.items():
        for it in its:
            rows.append({
                "date": day.isoformat(), "email_format": "tool", "section": sec,
                "section_heading": headings[sec], "position": it.position,
                "headline": it.headline, "clean_headline": it.headline, "url": it.short_url,
                "flags": ";".join(it.flags), "tier": it.tier, "source_url": it.source_url,
                "fno_symbol": it.fno_symbol, "prepared_by": prepared_by,
            })
    return rows


def review_rows(items: list[Item], day: date, prepared_by: str, now: datetime):
    rows = []
    for it in items:
        rows.append({
            "date": day.isoformat(), "prepared_by": prepared_by,
            "finalised_at": now.isoformat(timespec="seconds"), "item_id": it.id,
            "headline": it.headline, "short_url": it.short_url, "included": it.include,
            "suggested_section": it.suggested_section, "final_section": it.section,
            "suggested_tier": it.suggested_tier, "final_tier": it.tier,
            "suggested_position": it.suggested_position, "final_position": it.position if it.include else "",
            "section_changed": it.include and it.suggested_section != it.section,
            "order_changed": it.include and it.suggested_position != it.position,
            "flags": ";".join(it.flags),
        })
    return rows


def draft_path(data_dir: str, day: date) -> str:
    return f"{data_dir}/drafts/{day.isoformat()}.json"


def dump_draft(items: list[Item], day: date, saved_by: str, now: datetime, quarter: str, finalised=False) -> str:
    return json.dumps({"date": day.isoformat(), "saved_by": saved_by,
                       "saved_at": now.isoformat(timespec="seconds"), "quarter_label": quarter,
                       "finalised": finalised, "items": [it.to_dict() for it in items]},
                      ensure_ascii=False, indent=1)


def load_draft(text: str) -> dict:
    d = json.loads(text)
    d["items"] = [Item.from_dict(x) for x in d.get("items", [])]
    return d
