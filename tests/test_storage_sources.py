import base64
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from conftest import FakeResp
from core.sources import fetch_candidates, parse_feed, source_requests
from core.window import closed_reason, default_window, previous_trading_day
from core import records
from core.fno import parse_fno_csv
from core.models import Item
from core.pipeline import build_items, parse_urls
from core.store import ConflictError, GitHubStore, LocalStore

IST = ZoneInfo("Asia/Kolkata")


def test_local_store_conflict(tmp_path):
    s = LocalStore(tmp_path)
    sha = s.write_text("data/x.txt", "one", "m", None)
    s.write_text("data/x.txt", "two", "m", sha)
    with pytest.raises(ConflictError):
        s.write_text("data/x.txt", "three", "m", sha)       # stale sha


def test_github_store_read_write_conflict():
    calls = []

    class S:
        def get(self, url, **k):
            calls.append(("GET", url))
            return FakeResp(200, json_data={"content": base64.b64encode(b"hello").decode(),
                                            "encoding": "base64", "sha": "s1"})

        def put(self, url, json=None, **k):
            calls.append(("PUT", json["sha"]))
            if json["sha"] == "stale":
                return FakeResp(409, "conflict")
            return FakeResp(201, json_data={"content": {"sha": "s2"}})
    g = GitHubStore("me/repo", "data", "tok", session=S())
    assert g.read_text("data/a.csv") == ("hello", "s1")
    assert g.write_text("data/a.csv", "x", "m", "s1") == "s2"
    with pytest.raises(ConflictError):
        g.write_text("data/a.csv", "x", "m", "stale")


def test_history_and_review_roundtrip(cfg):
    it = Item("https://src/a", "India GDP grows", "https://tinyurl.com/a", section="ECO", tier="macro_data",
              position=1, suggested_section="ECO", suggested_tier="macro_data", suggested_position=2)
    day = date(2026, 12, 14)
    rows = records.history_rows({"ECO": [it]}, day, {"ECO": "ECONOMY & CURRENT AFFAIRS:"}, "Vishal")
    text = records.write_csv(records.replace_day([{"date": "2026-12-14", "url": "old"}], day, rows),
                             records.HISTORY_COLS)
    back = records.read_csv(text)
    assert len(back) == 1 and back[0]["prepared_by"] == "Vishal"
    rev = records.review_rows([it], day, "Vishal", datetime(2026, 12, 14, 7, 0, tzinfo=IST))
    assert rev[0]["order_changed"] is True and rev[0]["section_changed"] is False
    d = records.load_draft(records.dump_draft([it], day, "Vedang", datetime.now(IST), "Q2 2026"))
    assert d["saved_by"] == "Vedang" and d["items"][0].headline == "India GDP grows"


def test_reads_existing_labelled_csv():
    text = "﻿date,email_format,section,section_heading,position,headline,clean_headline,url,flags\n" \
           "2026-12-11,refined,IND,X,1,H,H,https://tinyurl.com/a,\n"
    assert records.read_csv(text)[0]["date"] == "2026-12-11"


def test_parse_fno_nse_format():
    text = ("UNDERLYING                                        ,SYMBOL    ,DEC-26\n"
            "Derivatives on Individual Securities,,\n"
            "NIFTY 50,NIFTY,75\n"
            "Oil And Natural Gas Corporation Limited,ONGC,2250\n")
    assert parse_fno_csv(text) == {"ONGC": "Oil And Natural Gas Corporation Limited"}


def test_parse_urls():
    assert parse_urls("https://a.com/x\nfoo https://b.com/y, https://a.com/x") == ["https://a.com/x", "https://b.com/y"]


def test_build_items_flags(cfg, matcher):
    class S:
        def get(self, url, params=None, **k):
            if "tinyurl.com/api-create" in url:
                return FakeResp(200, "https://tinyurl.com/n1")
            if "blocked" in url:
                return FakeResp(403, "no", url=url)
            return FakeResp(200, '<meta property="og:title" content="ONGC profit up- Moneycontrol.com">', url=url)
    new, notes = build_items([{"url": "https://mc.com/a"}, {"url": "https://blocked.com/b"}, {"url": "https://mc.com/a"}],
                             [], cfg, matcher, {"https://tinyurl.com/n1"}, session=S())
    assert len(new) == 2
    assert new[0].headline == "ONGC profit up" and new[0].fno_symbol == "ONGC"
    assert {"suffix_removed", "sent_recently"} <= set(new[0].flags)
    assert "action_required" in new[1].flags
    assert any("already in list" in n for n in notes)


RSS = """<rss><channel>
<item><title>RBI keeps repo rate unchanged - Mint</title><link>https://news.google.com/rss/articles/abc</link>
<pubDate>Mon, 14 Dec 2026 00:20:00 GMT</pubDate><source url="https://livemint.com">Mint</source></item>
<item><title>Old story - Mint</title><link>https://news.google.com/rss/articles/old</link>
<pubDate>Tue, 01 Dec 2026 00:30:00 GMT</pubDate><source url="https://livemint.com">Mint</source></item>
<item><title>ONGC profit jumps on higher output - Mint</title><link>https://news.google.com/rss/articles/ongc</link>
<pubDate>Mon, 14 Dec 2026 00:10:00 GMT</pubDate><source url="https://livemint.com">Mint</source></item>
</channel></rss>"""


def test_parse_feed_strips_google_news_publisher():
    items = parse_feed(RSS, "GN")
    assert items[0]["title"] == "RBI keeps repo rate unchanged" and items[0]["source"] == "Mint"


def _one_source(cfg):
    cfg["fetch"]["sources"] = [{"name": "Mint", "site": "livemint.com", "group": "All sections"}]


def test_fetch_window_scoring(cfg, matcher):
    _one_source(cfg)
    start, end = default_window(date(2026, 12, 14), cfg)     # Monday: Fri 09:00 to Mon 06:00
    out = fetch_candidates(cfg, start, end, recent=set(), matcher=matcher, fetch=lambda u: FakeResp(200, RSS))
    titles = [c["title"] for c in out["candidates"]]
    assert "Old story" not in titles and out["counts"]["outside_window"] == 1
    assert titles[0] == "RBI keeps repo rate unchanged"   # ties ONGC (profit 2 + F&O 3) on 5; newer wins
    ongc = next(c for c in out["candidates"] if c["fno_symbol"] == "ONGC")
    assert ongc["group"] == "All sections" and ongc["published_ist"].startswith("2026-12-14T05:40")
    assert out["counts"]["read"] == 3 and out["counts"]["kept"] == 2
    json.dumps(out)


def test_window_end_is_exclusive_and_recent_links_dropped(cfg):
    _one_source(cfg)
    start = datetime(2026, 12, 11, 9, 0, tzinfo=IST)
    end = datetime(2026, 12, 14, 5, 50, tzinfo=IST)           # RBI item is published exactly at 05:50
    out = fetch_candidates(cfg, start, end, recent={"https://news.google.com/rss/articles/ongc"},
                           fetch=lambda u: FakeResp(200, RSS))
    assert out["candidates"] == []
    assert out["counts"]["outside_window"] == 2 and out["counts"]["sent_recently"] == 1


def test_source_error_is_reported_not_fatal(cfg):
    _one_source(cfg)
    start, end = default_window(date(2026, 12, 14), cfg)
    out = fetch_candidates(cfg, start, end, recent=set(), fetch=lambda u: FakeResp(500, ""))
    assert out["errors"] and out["candidates"] == [] and out["counts"]["sources_failed"] == 1


def test_source_query_uses_padded_dates(cfg):
    _one_source(cfg)
    start, end = default_window(date(2026, 12, 14), cfg)
    url = source_requests(cfg, start, end)[0]["url"]
    assert "site%3Alivemint.com+after%3A2026-12-10+before%3A2026-12-15" in url


@pytest.mark.parametrize("day,start,end", [
    (date(2026, 12, 15), datetime(2026, 12, 14, 9, 0), datetime(2026, 12, 15, 6, 0)),   # Tue
    (date(2026, 12, 14), datetime(2026, 12, 11, 9, 0), datetime(2026, 12, 14, 6, 0)),   # Mon after weekend
    (date(2026, 12, 28), datetime(2026, 12, 24, 9, 0), datetime(2026, 12, 28, 6, 0)),   # after Christmas + weekend
    (date(2026, 11, 25), datetime(2026, 11, 23, 9, 0), datetime(2026, 11, 25, 6, 0)),   # after Guru Nanak Jayanti
])
def test_default_window(cfg, day, start, end):
    s, e = default_window(day, cfg)
    assert (s, e) == (start.replace(tzinfo=IST), end.replace(tzinfo=IST))


def test_closed_days(cfg):
    assert closed_reason(date(2026, 12, 25), cfg) == "Christmas"
    assert closed_reason(date(2026, 12, 19), cfg) == "weekend"
    assert closed_reason(date(2026, 12, 15), cfg) == ""
    assert previous_trading_day(date(2026, 1, 27), cfg) == date(2026, 1, 23)   # 26 Jan holiday + weekend


def test_normalize_repo():
    from core.store import normalize_repo
    for raw in ("me/app", "https://github.com/me/app", "https://github.com/me/app/",
                "https://github.com/me/app.git", " github.com/me/app "):
        assert normalize_repo(raw) == "me/app"
