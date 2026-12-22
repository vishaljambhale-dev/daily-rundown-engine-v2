"""core/ui.py: tokens match DESIGN.md, and feed text can never inject HTML."""
import re
from pathlib import Path

from core import ui


def test_light_and_dark_define_the_same_tokens():
    assert set(ui.TOKENS["light"]) == set(ui.TOKENS["dark"])
    assert ui.TOKENS["light"]["bg-page"] == "#F7F5F0" and ui.TOKENS["dark"]["primary"] == "#8FB0FF"


def test_mode_and_accents():
    assert ui.mode_of("dark") == "dark" and ui.mode_of(None) == "light" and ui.mode_of("LIGHT") == "light"
    assert ui.accent("ECO") == "#1F5F5B" and ui.accent("QUA", "dark") == "#B79AD6"
    assert ui.accent("UNCATEGORIZED") == ui.TOKENS["light"]["ink-3"]


def test_stylesheet_carries_every_token_for_the_mode():
    css = ui.stylesheet("dark")
    for k, v in ui.TOKENS["dark"].items():
        assert f"--{k}:{v}" in css
    assert "box-shadow: none" in css and "gradient" not in css


def test_feed_text_is_escaped_and_bad_links_dropped():
    x = {"title": "<script>alert(1)</script> Q2 profit", "url": "javascript:alert(1)", "source": "<b>X</b>",
         "section": "QUA", "relevance": 0.5,
         "versions": [{"title": "ok", "url": "https://example.com/a\" onmouseover=\"x", "source": "Mint"}]}
    html = ui.inspector_html(x, "Banks & Financials", "", lambda v: "–", "light")
    assert "<script>" not in html and "&lt;script&gt;" in html and "<b>X</b>" not in html
    assert "javascript:" not in html                       # Open Source link left out
    assert 'onmouseover="x' not in html                    # quote in a link cannot break out of href
    assert ui.safe_url("https://a.com/x") == "https://a.com/x" and ui.safe_url("data:text/html,x") == ""


def test_small_pieces():
    assert ui.domain("https://www.livemint.com/a") == "livemint.com"
    assert ui.relevance_html(None).endswith("n/a</span>") and "width:48px" in ui.relevance_html(1)
    assert "Uncategorised<b>2</b>" in ui.counts_html({"ECO": 1}, 2, "light")
    assert 'title="why"' in ui.stat_strip_html([("To Review", "138", "why")])
    assert "INT</span><b>2</b>" in ui.summary_html({"ECO": 1, "INT": 2}, "light")


def test_note_sheet_follows_the_export_text_exactly():
    text = ("Daily Rundown: October 13, 2026\n\nECONOMY & CURRENT AFFAIRS:\nRBI keeps <repo> rate\n"
            "https://tinyurl.com/a\n\nINTERNATIONAL:\nBrent steadies\nhttps://tinyurl.com/b\n")
    html = ui.note_sheet_html(text)
    assert html.count('class="title"') == 1 and html.count('class="head"') == 2
    assert html.count('class="link"') == 2 and html.count('class="hl"') == 2
    assert "ECONOMY &amp; CURRENT AFFAIRS:" in html and "&lt;repo&gt;" in html


def test_kept_widget_keys_are_never_buttons():
    """app.py re-assigns session values for keys with these prefixes; a button there would crash."""
    src = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    prefixes = ("win_", "show_hidden_", "cand_filter_", "order_sec_", "review_filter")
    for m in re.finditer(r'button\([^)]*key=f?"([^"]+)"', src):
        assert not m.group(1).startswith(prefixes), m.group(1)
