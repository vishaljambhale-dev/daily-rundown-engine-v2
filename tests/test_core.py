from datetime import date

import pytest

from conftest import FakeResp
from core import classify as classify_mod
from core.classify import classify, rule_section, select_examples
from core.cleaning import canonical_url, near_duplicates, strip_suffix, suffix_pattern
from core.gemini import GeminiError
from core.models import UNCATEGORIZED, Item
from core.ordering import apply_positions, standard_order
from core.quarter import quarter_label
from core.render import render_clean, section_heading
from core.scrape import extract_headline, fetch_headline
from core.shorten import ShortenError, shorten
from core.validate import validate


# ---------- quarter heading
@pytest.mark.parametrize("d,expected", [
    (date(2026, 12, 14), "Q2 2026"),   # user's example
    (date(2026, 7, 23), "Q1 2026"),    # matched the old "Q1 RESULTS" day
    (date(2026, 10, 16), "Q2 2026"),
    (date(2027, 1, 20), "Q3 2026"),
    (date(2027, 4, 25), "Q4 2027"),
])
def test_quarter_label_quarter_end(d, expected):
    assert quarter_label(d, "quarter_end") == expected


def test_quarter_label_fy_start():
    assert quarter_label(date(2027, 4, 25), "fy_start") == "Q4 2026"
    assert quarter_label(date(2026, 12, 14), "fy_start") == "Q2 2026"


def test_qua_heading(cfg):
    assert section_heading("QUA", date(2026, 12, 14), cfg) == "QUARTERLY RESULTS - Q2 2026:"
    assert section_heading("QUA", date(2026, 12, 14), cfg, "Q3 2026") == "QUARTERLY RESULTS - Q3 2026:"
    assert section_heading("ECO", date(2026, 12, 14), cfg) == "ECONOMY & CURRENT AFFAIRS:"


# ---------- cleaning (cases taken from sent rundowns)
@pytest.mark.parametrize("raw,clean", [
    ("NTPC ties up with Africa50 to develop power projects across Africa- Moneycontrol.com",
     "NTPC ties up with Africa50 to develop power projects across Africa"),
    ("360 ONE WAM Allots 33.33 Lakh Shares After Warrant Conversion | Market News & Analysis",
     "360 ONE WAM Allots 33.33 Lakh Shares After Warrant Conversion"),
    ("Meta nears deal - Reuters | Mint", "Meta nears deal"),
    ("L&T wins 'major' order", "L&T wins 'major' order"),
])
def test_strip_suffix(cfg, raw, clean):
    assert strip_suffix(raw, suffix_pattern(cfg["cleaning"]["publisher_suffixes"])) == clean


def test_canonical_url_drops_tracking():
    assert canonical_url("https://Site.com/a/?utm_source=x&id=5#top") == "https://site.com/a?id=5"


def test_near_duplicates_battery_waste(cfg):
    heads = ["Centre bans export of Li-ion battery waste, scrap to boost domestic recycling",
             "Centre bans export of Li-ion battery waste and scrap to boost recycling",
             "Tata Power clears pumped storage project"]
    pairs = near_duplicates(heads, cfg["cleaning"]["near_duplicate_threshold"])
    assert [(i, j) for i, j, _ in pairs] == [(0, 1)]


# ---------- scrape / shorten
def test_extract_headline_prefers_og():
    html = '<html><head><title>T - Site</title><meta property="og:title" content="OG title"></head></html>'
    assert extract_headline(html) == "OG title"
    assert extract_headline("<html><body><h1>Only H1</h1></body></html>") == "Only H1"


def test_fetch_headline_blocked():
    class S:
        def get(self, *a, **k):
            return FakeResp(403, "denied", url="https://x.com/a")
    head, _, err = fetch_headline("https://x.com/a", session=S())
    assert head is None and "403" in err


def test_shorten_ok_and_bad():
    class Ok:
        def get(self, *a, **k):
            return FakeResp(200, "http://tinyurl.com/abc123")
    assert shorten("https://x.com/a", session=Ok()) == "https://tinyurl.com/abc123"
    assert shorten("https://tinyurl.com/zz9") == "https://tinyurl.com/zz9"

    class Bad:
        def get(self, *a, **k):
            return FakeResp(200, "Error")
    with pytest.raises(ShortenError):
        shorten("https://x.com/a", session=Bad())


# ---------- F&O matching
@pytest.mark.parametrize("headline,sym", [
    ("ONGC Net profit jumps 112% to ₹17,034 cr", "ONGC"),
    ("Bharti Airtel Profit rises 9%, revenue beats estimates", "BHARTIARTL"),
    ("Mahindra & Mahindra Fin Net profit jumps 55%", "M&MFIN"),
    ("HDFC Life H1 profit rises 13%", "HDFCLIFE"),
    ("Tata Steel charts debt plan", "TATASTEEL"),
    ("SBI Q2 NII grows 15%", "SBIN"),
    ("Cupid Q2 profit jumps 133%", ""),
])
def test_fno_match(matcher, headline, sym):
    assert matcher.match(headline) == sym


# ---------- classification
def _items(matcher, heads):
    out = []
    for h in heads:
        it = Item(source_url=f"https://x.com/{len(out)}", headline=h, short_url=f"https://tinyurl.com/a{len(out)}")
        it.fno_symbol = matcher.match(h)
        out.append(it)
    return out


def test_rules(cfg, matcher):
    a, b, c = _items(matcher, ["ONGC Net profit jumps 112%", "SEBI eases InvIT norms", "Cupid Q2 profit jumps"])
    assert rule_section(a, cfg) == ("QUA", "")
    assert rule_section(b, cfg) == ("IND", "regulators_markets")
    assert rule_section(c, cfg) is None


def test_classify_with_model_and_rules(cfg, matcher, monkeypatch):
    its = _items(matcher, ["India, US wrap up trade talks", "ONGC Net profit jumps 112%",
                           "Cupid Q2 profit jumps 133%", "SEBI eases InvIT norms"])

    def fake(prompt, schema, *a, **k):
        assert "Examples from past rundowns" in prompt
        return [{"id": its[0].id, "section": "ECO", "tier": "trade_diplomacy", "confidence": 0.9},
                {"id": its[1].id, "section": "QUA", "tier": "energy_power", "confidence": 0.9},
                {"id": its[2].id, "section": "QUA", "tier": "fmcg_consumer", "confidence": 0.8},
                {"id": its[3].id, "section": "ECO", "tier": "policy_budget", "confidence": 0.5}]
    monkeypatch.setattr(classify_mod, "generate_json", fake)
    assert classify(its, cfg, "key", "m", [("x", "ECO")]) == []
    assert [i.section for i in its] == ["ECO", "QUA", "IND", "IND"]
    assert its[1].tier == "energy_power"
    assert "results_not_fno" in its[2].flags          # non-F&O results kept out of QUA
    assert its[3].tier == "regulators_markets" and "rule_override" in its[3].flags
    assert its[0].suggested_section == "ECO"


def test_classify_failure_is_explicit(cfg, matcher, monkeypatch):
    its = _items(matcher, ["India, US wrap up trade talks"])

    def boom(*a, **k):
        raise GeminiError("Gemini model 'x' failed: HTTP 404")
    monkeypatch.setattr(classify_mod, "generate_json", boom)
    errors = classify(its, cfg, "key", "x", [])
    assert errors and "404" in errors[0]
    assert its[0].section == UNCATEGORIZED and "llm_error" in its[0].flags   # not ECO


def test_select_examples(cfg):
    rows = [{"date": f"2026-11-{d:02d}", "section": "ECO", "clean_headline": f"h{d}"} for d in range(1, 20)]
    ex = select_examples(rows, 3, ["ECO", "INT"])
    assert [h for h, _ in ex] == ["h19", "h18", "h17"]


# ---------- ordering, render, validate
def test_standard_order_by_tier_then_fno(cfg):
    a = Item("u1", "Misc company news", "https://tinyurl.com/a", section="IND", tier="other")
    b = Item("u2", "SEBI rule", "https://tinyurl.com/b", section="IND", tier="regulators_markets")
    c = Item("u3", "Order win", "https://tinyurl.com/c", section="IND", tier="orders_capex")
    d = Item("u4", "Order win F&O", "https://tinyurl.com/d", section="IND", tier="orders_capex", fno_symbol="LT")
    grouped = standard_order([a, b, c, d], cfg)
    assert [i.headline for i in grouped["IND"]] == ["SEBI rule", "Order win F&O", "Order win", "Misc company news"]


def test_render_clean_format(cfg):
    a = Item("u", "India GDP grows", "https://tinyurl.com/a", section="ECO", tier="macro_data")
    q = Item("u", "ONGC profit up", "https://tinyurl.com/b", section="QUA", tier="energy_power", fno_symbol="ONGC")
    grouped = standard_order([a, q], cfg)
    apply_positions(grouped)
    out = render_clean(grouped, date(2026, 12, 14), cfg)
    assert out == ("ECONOMY & CURRENT AFFAIRS:\nIndia GDP grows\nhttps://tinyurl.com/a\n\n"
                   "QUARTERLY RESULTS - Q2 2026:\nONGC profit up\nhttps://tinyurl.com/b\n")


def test_validate_catches_past_defects(cfg):
    corrupted = Item("u", "SEBI retains BSE 200", "https://tinyurl.com/24w43wgwSEBI mulls early payout",
                     section="IND")
    suffix = Item("u", "Meta nears deal- Moneycontrol.com", "https://tinyurl.com/z1", section="INT")
    nolink = Item("u", "One dead in Kyiv attack", "", section="INT")
    dup_a = Item("u", "Customs duty relief", "https://tinyurl.com/same", section="ECO")
    dup_b = Item("u", "Customs duty relief again", "https://tinyurl.com/same", section="ECO")
    uncat = Item("u", "Something", "https://tinyurl.com/q", section=UNCATEGORIZED)
    errs = " | ".join(validate([corrupted, suffix, nolink, dup_a, dup_b, uncat], cfg))
    for needle in ["not a clean TinyURL", "Publisher tag", "Same link used twice", "Not categorised"]:
        assert needle in errs
    assert validate([Item("u", "Fine", "https://tinyurl.com/ok", section="ECO")], cfg) == []
