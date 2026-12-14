import base64
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from conftest import FakeResp
from collector.collect import collect, lookback_hours, parse_feed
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
<pubDate>Mon, 14 Dec 2026 00:30:00 GMT</pubDate><source url="https://livemint.com">Mint</source></item>
<item><title>Old story - Mint</title><link>https://news.google.com/rss/articles/old</link>
<pubDate>Tue, 01 Dec 2026 00:30:00 GMT</pubDate><source url="https://livemint.com">Mint</source></item>
<item><title>ONGC profit jumps on higher output - Mint</title><link>https://news.google.com/rss/articles/ongc</link>
<pubDate>Mon, 14 Dec 2026 00:10:00 GMT</pubDate><source url="https://livemint.com">Mint</source></item>
</channel></rss>"""


def test_parse_feed_strips_google_news_publisher():
    items = parse_feed(RSS, "GN")
    assert items[0]["title"] == "RBI keeps repo rate unchanged" and items[0]["source"] == "Mint"


def test_collect_window_scoring(cfg, tmp_path):
    (tmp_path / "fno_symbols.csv").write_text("symbol,name\nONGC,Oil And Natural Gas Corporation Limited\n")
    cfg["collector"]["google_news"]["queries"] = ["one"]
    now = datetime(2026, 12, 14, 6, 0, tzinfo=IST)
    out = collect(cfg, tmp_path, date(2026, 12, 14), now, fetch=lambda u: FakeResp(200, RSS))
    titles = [c["title"] for c in out["candidates"]]
    assert "Old story" not in titles and out["counts"]["old"] == 1
    assert titles[0] == "RBI keeps repo rate unchanged"   # ties ONGC (profit 2 + F&O 3) on 5; newer wins
    ongc = next(c for c in out["candidates"] if c["fno_symbol"] == "ONGC")
    assert ongc["via"] == "google_news"
    json.dumps(out)


def test_feed_error_is_reported_not_fatal(cfg, tmp_path):
    cfg["collector"]["google_news"]["queries"] = ["one"]
    out = collect(cfg, tmp_path, date(2026, 12, 14), datetime(2026, 12, 14, 6, 0, tzinfo=IST),
                  fetch=lambda u: FakeResp(500, ""))
    assert out["feed_errors"] and out["candidates"] == []


def test_monday_lookback(cfg):
    assert lookback_hours(date(2026, 12, 14), cfg) == 74      # Monday
    assert lookback_hours(date(2026, 12, 15), cfg) == 26
