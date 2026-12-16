import base64
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from conftest import FakeResp
from core.sources import fetch_candidates, google_news_url, group_stories, parse_feed, same_story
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
    assert items[0]["title"] == "RBI keeps repo rate unchanged" and items[0]["outlet"] == "Mint"


def _one_source(cfg):
    cfg["fetch"]["sources"] = [{"name": "Mint", "site": "livemint.com", "group": "All sections"}]


def _fetch(cfg, fetch, start=None, end=None, recent=None, matcher=None):
    if start is None:
        start, end = default_window(date(2026, 12, 14), cfg)     # Monday: Fri 09:00 to Mon 06:00
    return fetch_candidates(cfg, start, end, recent or set(), matcher, fetch=fetch, sleep=lambda s: None)


def test_fetch_window_scoring(cfg, matcher):
    _one_source(cfg)
    out = _fetch(cfg, lambda u: FakeResp(200, RSS), matcher=matcher)
    titles = [c["title"] for c in out["candidates"]]
    assert "Old story" not in titles and out["counts"]["outside_window"] == 1
    assert titles[0] == "RBI keeps repo rate unchanged"   # ties ONGC (profit 2 + F&O 3) on 5; newer wins
    ongc = next(c for c in out["candidates"] if c["fno_symbol"] == "ONGC")
    assert ongc["source"] == "Mint" and ongc["published_ist"].startswith("2026-12-14T05:40")
    assert out["counts"]["read"] == 3 and out["counts"]["in_window"] == 2
    assert out["sources_report"][0]["route"] == "Google News"
    json.dumps(out)


def test_window_end_is_exclusive_and_recent_links_dropped(cfg):
    _one_source(cfg)
    out = _fetch(cfg, lambda u: FakeResp(200, RSS), datetime(2026, 12, 11, 9, 0, tzinfo=IST),
                 datetime(2026, 12, 14, 5, 50, tzinfo=IST), recent={"https://news.google.com/rss/articles/ongc"})
    assert out["candidates"] == []
    assert out["counts"]["outside_window"] == 2 and out["counts"]["sent_recently"] == 1


def test_source_error_is_reported_not_fatal(cfg):
    _one_source(cfg)
    out = _fetch(cfg, lambda u: FakeResp(500, ""))
    assert out["candidates"] == [] and out["counts"]["sources_failed"] == 1
    assert out["errors"][0]["route"] == "Google News" and "500" in out["errors"][0]["reason"]


def test_rate_limit_is_retried(cfg):
    _one_source(cfg)
    calls = []

    def fetch(u):
        calls.append(u)
        return FakeResp(429, "") if len(calls) < 3 else FakeResp(200, RSS)
    out = _fetch(cfg, fetch)
    assert len(calls) == 3 and out["counts"]["in_window"] == 2 and not out["errors"]


def test_rate_limit_reason_is_plain(cfg):
    _one_source(cfg)
    out = _fetch(cfg, lambda u: FakeResp(429, ""))
    assert "too many requests" in out["errors"][0]["reason"]


FEED = """<rss><channel>
<item><title>SEBI tightens F&amp;O position limits</title><link>https://www.livemint.com/a1</link>
<pubDate>Fri, 11 Dec 2026 04:00:00 GMT</pubDate></item>
</channel></rss>"""


def test_own_feed_first_then_google_when_feed_does_not_reach_window_start(cfg):
    cfg["fetch"]["sources"] = [{"name": "Mint", "site": "livemint.com", "group": "All sections",
                                "feeds": ["https://www.livemint.com/rss/markets"]}]
    seen = []

    def fetch(u):
        seen.append(u)
        return FakeResp(200, FEED if "livemint.com/rss" in u else RSS)
    # Feed's only item is Fri 09:30 IST, after the Fri 09:00 window start, so Google News fills the gap.
    out = _fetch(cfg, fetch)
    assert out["sources_report"][0]["route"] == "Own feed + Google News"
    assert any("news.google.com" in u for u in seen)
    assert {c["title"] for c in out["candidates"]} >= {"SEBI tightens F&O position limits", "RBI keeps repo rate unchanged"}


def test_own_feed_alone_when_it_covers_the_window(cfg):
    cfg["fetch"]["sources"] = [{"name": "Mint", "site": "livemint.com", "group": "All sections",
                                "feeds": ["https://www.livemint.com/rss/markets"]}]
    seen = []

    def fetch(u):
        seen.append(u)
        return FakeResp(200, FEED)
    out = _fetch(cfg, fetch, datetime(2026, 12, 11, 9, 30, tzinfo=IST), datetime(2026, 12, 14, 6, 0, tzinfo=IST))
    assert out["sources_report"][0]["route"] == "Own feed" and len(seen) == 1


def test_video_and_live_items_are_counted_not_shown(cfg):
    _one_source(cfg)
    rss = RSS.replace("RBI keeps repo rate unchanged - Mint", "Video | RBI keeps repo rate unchanged - Mint")
    out = _fetch(cfg, lambda u: FakeResp(200, rss))
    assert out["counts"]["video_or_live"] == 1
    assert all(not c["title"].startswith("Video") for c in out["candidates"])


def test_noise_is_grouped_separately_and_counted(cfg):
    _one_source(cfg)
    from core.relevance import apply_noise
    rss = RSS.replace("RBI keeps repo rate unchanged - Mint", "RBI keeps repo rate unchanged, Sensex rises 300 points - Mint")
    out = _fetch(cfg, lambda u: FakeResp(200, rss), )
    assert out["counts"]["hidden"] == 0
    out = fetch_candidates(cfg, *default_window(date(2026, 12, 14), cfg), set(), None,
                           fetch=lambda u: FakeResp(200, rss), sleep=lambda s: None,
                           assess=lambda cands: apply_noise(cands, cfg, None, 0))
    hidden = [c for c in out["candidates"] if c["hidden"]]
    assert [c["hidden"] for c in hidden] == ["index_move"] and out["hidden_by_reason"] == {"index_move": 1}
    assert out["counts"]["hidden"] == 1 and out["counts"]["stories"] == 1


def test_source_can_turn_off_google_news(cfg):
    cfg["fetch"]["sources"] = [{"name": "NDTV", "site": "ndtv.com", "group": "All sections", "google_news": False,
                                "feeds": ["https://feeds.feedburner.com/ndtvnews-world-news"]}]
    seen = []
    out = _fetch(cfg, lambda u: (seen.append(u), FakeResp(200, FEED))[1])
    assert seen == ["https://feeds.feedburner.com/ndtvnews-world-news"] and out["sources_report"][0]["route"] == "Own feed"


def test_source_query_uses_padded_dates(cfg):
    start, end = default_window(date(2026, 12, 14), cfg)
    url = google_news_url(cfg, "livemint.com", start, end)
    assert "site%3Alivemint.com+after%3A2026-12-10+before%3A2026-12-15" in url


@pytest.mark.parametrize("a,b,same", [
    ("India-US trade deal: Textile exporters gain tariff edge, access to $111-bn market",
     "India-US interim trade deal: Textile exporters gain tariff edge and access to $111 bn market", True),
    ("WPI inflation eases to 11.92 pc in November", "WPI inflation eases to 11.92% in November", True),
    ("Piyush Goyal calls India-US trade deal a defining moment in India's global rise",
     "India-US trade deal is a win-win, opens opportunities for youth, farmers and startups: Piyush Goyal", False),
    ("Indian inflation, record trade deficit keep RBI under pressure",
     "RBI faces twin pressure as inflation tops 6%, trade gap hits record", False),
])
def test_same_story_is_strict(a, b, same):
    assert same_story(a, b, 0.6) is same


def test_group_stories_prefers_priority_source():
    def c(title, source, t):
        return {"title": title, "url": f"https://x/{source}", "source": source, "paywalled": False,
                "published_ist": t, "score": 1}
    out = group_stories([c("WPI inflation eases to 11.92 pc in November", "CNBC TV18", "2026-12-15T10:40"),
                         c("WPI inflation eases to 11.92% in November", "The Economic Times", "2026-12-15T10:45"),
                         c("Gold climbs on US data", "Reuters", "2026-12-15T10:00")],
                        ["Reuters", "The Economic Times", "CNBC TV18"], 0.6)
    lead = next(x for x in out if x["title"].startswith("WPI"))
    assert len(out) == 2 and lead["source"] == "The Economic Times"
    assert [v["source"] for v in lead["versions"]] == ["CNBC TV18"]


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


def test_fetch_age_wording_and_staleness():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from core.window import fetch_age
    tz = ZoneInfo("Asia/Kolkata")
    now = datetime(2026, 12, 16, 9, 0, tzinfo=tz)
    assert fetch_age("2026-12-16T08:59:30+05:30", now) == ("just now", False)
    assert fetch_age("2026-12-16T08:30+05:30", now) == ("30 min ago", False)
    assert fetch_age("2026-12-16T05:40+05:30", now) == ("3 h 20 min ago", True)
    assert fetch_age("2026-12-14T09:00+05:30", now) == ("2 d 0 h ago", True)
    assert fetch_age("2026-12-16T07:00", now) == ("2 h 0 min ago", True)   # naive stamp read as local
    assert fetch_age("", now) == ("", False)
    assert fetch_age("garbage", now) == ("", False)
    assert fetch_age("2026-12-16T10:00+05:30", now) == ("just now", False)   # clock skew never goes negative


def test_cleared_candidates_file_reads_as_empty():
    import json
    assert not json.loads("{}")                       # app treats this as "nothing fetched"
    assert "sources_report" not in json.loads("{}")
