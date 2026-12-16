from datetime import date

import pytest

from conftest import FakeResp
from core.classify import classify, rule_section
from core.cleaning import canonical_url, near_duplicates, strip_suffix, suffix_pattern
from core.learned import SectionModel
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


HISTORY = [
    {"section": "ECO", "clean_headline": "India, Canada begin sixth round of trade talks"},
    {"section": "ECO", "clean_headline": "India, US close to finalising trade deal talks"},
    {"section": "ECO", "clean_headline": "India's GDP growth beats RBI forecast in June quarter"},
    {"section": "INT", "clean_headline": "Trump weighs new strikes on Iran"},
    {"section": "INT", "clean_headline": "Russia says Ukraine resumes attacks on oil refineries"},
    {"section": "IND", "clean_headline": "Tata Power clears pumped storage project"},
    {"section": "IND", "clean_headline": "L&T wins multiple orders worth up to 2,500 crore"},
    {"section": "QUA", "clean_headline": "ONGC Net profit falls 9% sequentially, misses estimates"},
    {"section": "QUA", "clean_headline": "Titan Net profit zooms 56%, beats estimates"},
]


def test_section_model_learns_from_history(cfg):
    m = SectionModel(HISTORY, ["ECO", "INT", "IND", "QUA"])
    assert m.trained
    sec, p = m.predict("India, UK trade talks resume")
    assert sec == "ECO" and 0 < p <= 1
    assert m.predict("Iran warns US over new strikes")[0] == "INT"
    assert not SectionModel([], ["ECO", "INT"]).trained


def test_classify_with_model_and_rules(cfg, matcher):
    its = _items(matcher, ["India, US wrap up trade talks", "ONGC Net profit jumps 112%",
                           "Cupid Q2 profit jumps 133%, beats estimates", "SEBI eases InvIT norms"])
    assert classify(its, cfg, HISTORY) == []
    assert [i.section for i in its] == ["ECO", "QUA", "IND", "IND"]
    assert its[0].tier == "trade_diplomacy" and its[0].suggested_section == "ECO"
    assert its[1].tier == "energy_power"              # sector keyword
    assert "results_not_fno" in its[2].flags          # non-F&O results kept out of QUA
    assert its[3].tier == "regulators_markets"


def test_qua_kept_but_flagged_without_fno_list(cfg, matcher):
    its = _items(matcher, ["Cupid Q2 profit jumps 133%, beats estimates"])
    classify(its, cfg, HISTORY, fno_loaded=False)
    assert its[0].section == "QUA" and "fno_unverified" in its[0].flags


def test_no_history_is_explicit(cfg, matcher):
    its = _items(matcher, ["India, US wrap up trade talks"])
    errors = classify(its, cfg, [])
    assert errors and "Reference data" in errors[0]
    assert its[0].section == UNCATEGORIZED and "no_model" in its[0].flags   # not ECO


@pytest.mark.parametrize("headline,section,tier", [
    ("Cabinet approves VGF plan for grid-scale energy storage", "ECO", "policy_budget"),
    ("October wholesale inflation rises to 12.29%", "ECO", "macro_data"),
    ("Brent crude crosses $96 a barrel", "INT", "energy_commodities"),
    ("Fed raises rates, sees more hikes coming", "INT", "global_macro"),
    ("AU Small Finance Bank raises 6,000 crore through QIP", "IND", "fundraising"),
    ("Lupin gets USFDA nod for generic drug", "IND", "pharma"),
    ("Wipro Net profit falls 1.4%", "QUA", "it_services"),
    ("Some unrelated headline", "IND", "other"),
])
def test_tier_keywords(cfg, headline, section, tier):
    from core.tiers import assign_tier
    assert assign_tier(headline, section, cfg) == tier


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
    assert out == ("Daily Rundown: December 14, 2026\n\n"
                   "ECONOMY & CURRENT AFFAIRS:\nIndia GDP grows\nhttps://tinyurl.com/a\n\n"
                   "QUARTERLY RESULTS - Q2 2026:\nONGC profit up\nhttps://tinyurl.com/b\n")
    assert render_clean(grouped, date(2026, 12, 14), cfg, title=False).startswith("ECONOMY")


def test_rundown_title_has_no_leading_zero(cfg):
    from core.render import rundown_title
    assert rundown_title(date(2026, 1, 5), cfg) == "Daily Rundown: January 5, 2026"


def test_category_and_publisher_tags_stripped(cfg):
    from core.cleaning import cfg_suffix_pattern
    pat = cfg_suffix_pattern(cfg)
    cases = {
        "Tata Steel Q3 profit rises 20% | Companies News - Business Standard": "Tata Steel Q3 profit rises 20%",
        "RBI keeps repo rate unchanged | Economy News | Mint": "RBI keeps repo rate unchanged",
        "Sensex outlook: Five things to watch - The Economic Times": "Sensex outlook: Five things to watch",
        "Infosys wins $1.5 bn deal - BusinessLine": "Infosys wins $1.5 bn deal",
        "Good news for telecom stocks": "Good news for telecom stocks",            # no separator: kept
        "Vedanta demerger: what it means for shareholders": "Vedanta demerger: what it means for shareholders",
    }
    for raw, clean in cases.items():
        assert strip_suffix(raw, pat) == clean, raw


def test_cut_feed_title_replaced_by_article_title(cfg, monkeypatch):
    import core.pipeline as pl
    monkeypatch.setattr(pl, "fetch_headline",
                        lambda url, session=None: ("Adani Ports to buy stake in Australian terminal for $1 bn - Mint", url, ""))
    monkeypatch.setattr(pl, "shorten", lambda url, session=None: "https://tinyurl.com/x1")
    new, _ = pl.build_items([{"url": "https://www.livemint.com/a", "headline": "Adani Ports to buy stake in...",
                              "origin": "candidate"}], [], cfg, None, set())
    assert new[0].headline == "Adani Ports to buy stake in Australian terminal for $1 bn"
    # a complete feed title is used as is, with no page fetch
    monkeypatch.setattr(pl, "fetch_headline", lambda *a, **k: (_ for _ in ()).throw(AssertionError("fetched")))
    new, _ = pl.build_items([{"url": "https://www.livemint.com/b", "headline": "HDFC Bank raises FD rates",
                              "origin": "candidate"}], [], cfg, None, set())
    assert new[0].headline == "HDFC Bank raises FD rates"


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


def _order_items(cfg):
    from core.models import Item
    its = [Item(source_url=f"https://x/{i}", headline=h) for i, h in enumerate(["T1", "T2", "M1", "M2"])]
    for it, tier, pos in zip(its, ["trade_diplomacy", "trade_diplomacy", "macro_data", "macro_data"], [1, 2, 3, 4]):
        it.section, it.tier, it.position = "ECO", tier, pos
    return its


def test_normalize_sections_keeps_tier_groups(cfg):
    from core.ordering import normalize_sections
    its = _order_items(cfg)
    its[2].tier = "trade_diplomacy"           # M1 retagged: joins the trade group, keeps relative order
    out = normalize_sections(its, cfg)["ECO"]
    assert [i.headline for i in out] == ["T1", "T2", "M1", "M2"]
    its[0].tier = "macro_data"                # T1 retagged to macro: moves into that group
    out = normalize_sections(its, cfg)["ECO"]
    assert [i.headline for i in out] == ["T2", "M1", "T1", "M2"] and [i.position for i in out] == [1, 2, 3, 4]


def test_move_to_position_joins_neighbour_tier(cfg):
    from core.ordering import move_to_position, normalize_sections
    its = _order_items(cfg)
    sec = normalize_sections(its, cfg)["ECO"]
    out = move_to_position(sec, sec[3], 1)    # M2 to the top: becomes trade_diplomacy
    assert [i.headline for i in out] == ["M2", "T1", "T2", "M1"] and out[0].tier == "trade_diplomacy"
    assert [i.headline for i in normalize_sections(its, cfg)["ECO"]] == ["M2", "T1", "T2", "M1"]


def test_tier_labels(cfg):
    from core.ordering import tier_label
    assert tier_label(cfg, "trade_diplomacy") == "Trade & Diplomacy"
    assert tier_label(cfg, "unknown_tier") == "Unknown Tier"
