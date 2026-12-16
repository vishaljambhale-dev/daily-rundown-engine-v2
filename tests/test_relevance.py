"""Noise rules, relevance score and the component package layout."""
from pathlib import Path

import pytest

from core.relevance import NoiseRules, RelevanceModel, apply_noise

ART = "https://www.thehindubusinessline.com/economy/some-story/article1.ece"


@pytest.mark.parametrize("title,url,reason", [
    # the five named as useless, plus other noise from the 16 Dec fetch
    ('"Very Fruitful Conversation": PM Modi Reshares Giorgia Meloni\'s "Strong Bond" X Post', ART, "off_topic"),
    ("Social Media Influencer Nagma Shaikh Arrested For Possessing MD Drugs Worth Rs 45 Lakh", ART, "off_topic"),
    ("IPL 2027 to start on March 27, final to be played on May 30 - Report", ART, "off_topic"),
    ("An immigration officer is charged with murder for shooting Alex Pretti in Minneapolis", ART, "off_topic"),
    ("Firing outside Ekta Kapoor's Balaji Telefilms office in Mumbai; no injuries reported", ART, "off_topic"),
    ("Stick to companies with clear fundamentals amid volatility: Deven Choksey", ART, "investment_call"),
    ("Gold, silver prices India forecast: Where should investors bet in 2027?", ART, "investment_call"),
    ("Jubilant FoodWorks among 6 stocks showing RSI trending up", ART, "technical"),
    ("Sensex falls 800 pts, Nifty near 25,700: Selling in IT shares", ART, "index_move"),
    ("Stock markets pare early gains on elevated domestic inflation reading", ART, "index_move"),
    ("Stock Market LIVE Today: Nifty, Sensex Updates & Business News", ART, "live_or_price"),
    ("Incred Holdings Ltd.", ART, "too_short"),
    ("Nifty's next bull run? ICICI Direct flags key signals for 2027",
     "https://economictimes.indiatimes.com/markets/stocks/news/x/slideshow/1.cms", "page_type"),
    ("Some world story about a summit and trade", "https://www.ndtv.com/india-news/some-story-123", "section"),
])
def test_noise_is_hidden(cfg, title, url, reason):
    assert NoiseRules(cfg).reason(title, url) == reason


@pytest.mark.parametrize("title,url", [
    ("India-US interim trade deal: Legal review, Cabinet approval next; no signing timeline yet", ART),
    ("Centre imposes anti-dumping duty on Chinese copper cables for 5 yrs", ART),
    ("SEBI tightens F&O position limits after review of retail losses", ART),
    ("SEBI live hearing on F&O rules concludes, order reserved", ART),          # always_keep beats 'live'
    ("Embassy Office Parks REIT to enter Nifty 500, becomes only investment trust in Nifty Midcap 150", ART),
    ("Gold slips on Fed rate-hike bets", ART),
    ("G20 leaders diverge from Trump before he dines with Xi", "https://www.ndtv.com/world-news/g20-123"),
])
def test_relevant_headlines_pass(cfg, title, url):
    assert NoiseRules(cfg).reason(title, url) == ""


def test_index_moves_hidden_even_with_regulator_name(cfg):
    assert NoiseRules(cfg).reason("Sensex falls 500 points as RBI holds rates", ART) == "index_move"


def test_relevance_model_ranks_past_picks_above_skips():
    m = RelevanceModel(["Centre approves PLI scheme for textiles", "RBI holds repo rate, cuts CRR",
                        "Tata Steel wins order for rail project"],
                       ["Actor arrested in Mumbai", "Cricket team announces squad"])
    assert m.score("RBI cuts CRR again") > 0.5 > m.score("Actor squad arrested")
    assert m.score("zzz qqq") == 0.5      # nothing known: neutral, never hidden on no evidence


def test_apply_noise_hides_by_score_only_after_enough_skips(cfg):
    m = RelevanceModel(["RBI holds repo rate", "RBI policy review", "Repo rate decision"] * 100,
                       ["Weekend festival photos", "Festival crowd photos", "Weekend visitors"] * 100)
    def cands():
        return [{"title": "Weekend festival photos released for visitors", "url": ART},
                {"title": "RBI holds repo rate unchanged again", "url": ART}]
    few = cands()
    apply_noise(few, cfg, m, negatives_seen=10)
    assert [c["hidden"] for c in few] == ["", ""] and few[0]["relevance"] < 0.5
    many = cands()
    counts = apply_noise(many, cfg, m, negatives_seen=500)
    assert [c["hidden"] for c in many] == ["low_relevance", ""] and counts == {"low_relevance": 1}


def test_component_folder_does_not_shadow_function():
    """A folder named like the exported function made Python return the folder:
    "TypeError: 'module' object is not callable"."""
    pkg = Path(__file__).resolve().parent.parent / "components"
    folders = {p.name for p in pkg.iterdir() if p.is_dir() and not p.name.startswith("__")}
    assert "order_list" not in folders and (pkg / "order_list_frontend" / "index.html").exists()
    assert "order_list_frontend" in (pkg / "__init__.py").read_text()
