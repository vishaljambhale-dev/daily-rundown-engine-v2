"""Look and feel from DESIGN.md: colour tokens, the page stylesheet and small HTML pieces.

Presentation only. Nothing here reads or writes data. Every piece of text that can come
from a feed (headlines, sources, links) is escaped before it goes into HTML.
"""
from html import escape
from urllib.parse import urlsplit

TOKENS = {
    "light": {
        "bg-page": "#F7F5F0", "bg-panel": "#FFFFFF", "bg-sunken": "#F0EDE6", "bg-selected": "#EEF1F9",
        "border-hairline": "#E2DED5", "border-strong": "#CFC9BC",
        "ink-1": "#16181D", "ink-2": "#4A4F5A", "ink-3": "#7A7F8A", "ink-4": "#A3A7AF",
        "primary": "#1D3B8B", "on-primary": "#FFFFFF",
        "eco": "#1F5F5B", "int": "#8A3B2C", "ind": "#8A6A1F", "qua": "#5B3F7A",
        "fresh": "#2F7D4F", "stale": "#A66A12", "error": "#A32D2D", "warning": "#A66A12",
        "banner-info": "#EEF1F9", "banner-warning": "#FBF5EB", "banner-error": "#F9EFEF", "banner-fresh": "#EFF7F2",
    },
    "dark": {
        "bg-page": "#0F1115", "bg-panel": "#161A21", "bg-sunken": "#1B2028", "bg-selected": "#1C2438",
        "border-hairline": "#262B35", "border-strong": "#3A4150",
        "ink-1": "#ECEAE5", "ink-2": "#B4B8C0", "ink-3": "#8A909B", "ink-4": "#5C626D",
        "primary": "#8FB0FF", "on-primary": "#0F1115",
        "eco": "#5FB3AC", "int": "#D98A78", "ind": "#D1B15F", "qua": "#B79AD6",
        "fresh": "#6CC38F", "stale": "#E0A44A", "error": "#F08A8A", "warning": "#E0A44A",
        "banner-info": "#192033", "banner-warning": "#262015", "banner-error": "#29171A", "banner-fresh": "#15241C",
    },
}

FONTS_URL = ("https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500"
             "&family=IBM+Plex+Sans:wght@400;500;600&family=Newsreader:opsz,wght@6..72,400;6..72,500;6..72,600"
             "&display=swap")
SERIF = "'Newsreader', Georgia, 'Times New Roman', serif"
SANS = "'IBM Plex Sans', system-ui, -apple-system, 'Segoe UI', sans-serif"
MONO = "'IBM Plex Mono', ui-monospace, 'SFMono-Regular', Consolas, monospace"


def mode_of(theme_type) -> str:
    return "dark" if str(theme_type or "").lower() == "dark" else "light"


def accent(section: str, mode: str = "light") -> str:
    """Category ink for ECO/INT/IND/QUA; ink-3 for anything else (Uncategorised)."""
    t = TOKENS[mode_of(mode)]
    return t.get(str(section).lower(), t["ink-3"])


def safe_url(url: str) -> str:
    """Only http(s) links become clickable; anything else (javascript:, data:) is dropped."""
    url = (url or "").strip()
    return escape(url, quote=True) if urlsplit(url).scheme in ("http", "https") else ""


def domain(url: str) -> str:
    """'livemint.com' from a full link, for showing where a headline came from."""
    host = urlsplit((url or "").strip()).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def stylesheet(mode: str) -> str:
    t = TOKENS[mode_of(mode)]
    v = ";".join(f"--{k}:{val}" for k, val in t.items())
    return f"""<style>
@import url('{FONTS_URL}');
:root {{{v}; --serif:{SERIF}; --sans:{SANS}; --mono:{MONO};}}
html, body, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], button, input, textarea, select,
[data-testid="stMarkdownContainer"], [data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"] {{font-family: var(--sans);}}
.block-container, [data-testid="stMainBlockContainer"] {{padding-top: 2rem; padding-left: 2.5rem; padding-right: 2.5rem; padding-bottom: 2rem;}}
[data-testid="stSidebarUserContent"] {{padding-top: 1rem;}}
[data-testid="stHeader"] {{background: transparent;}}

/* type */
h1, .rd-title {{font-family: var(--serif) !important; font-size: 28px !important; line-height: 34px !important; font-weight: 600 !important;
               color: var(--ink-1); padding: 0 !important; margin: 0 !important; letter-spacing: 0;}}
h2, h3 {{font-family: var(--sans) !important; font-size: 15px !important; line-height: 20px !important; font-weight: 600 !important;
        color: var(--ink-1); padding: 0 0 4px 0 !important;}}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{font-size: 12px; line-height: 16px; color: var(--ink-3);}}
[data-testid="stWidgetLabel"] p {{font-size: 12px !important; font-weight: 500; color: var(--ink-2);}}
code, pre, .rd-mono {{font-family: var(--mono) !important; font-variant-numeric: tabular-nums;}}

/* cards: 1px hairline, panel surface, no shadow */
[class*="st-key-card_"] {{background: var(--bg-panel); border: 1px solid var(--border-hairline); border-radius: 6px; padding: 20px;}}
[data-testid="stVerticalBlockBorderWrapper"], [data-testid="stExpander"] details {{box-shadow: none !important;}}
[data-testid="stExpander"] details {{border: 1px solid var(--border-hairline); border-radius: 6px; background: var(--bg-panel);}}
[data-testid="stExpander"] summary p {{font-size: 14px; font-weight: 500;}}
[data-testid="stSidebar"] [data-testid="stExpander"] details {{background: transparent;}}

/* buttons: one primary per card, secondary is a hairline outline */
.stButton button, .stDownloadButton button, [data-testid="stPopover"] button, button[data-testid^="stBaseButton"] {{
  width: 100%; min-height: 2.25rem; font-weight: 500; font-size: 14px; border-radius: 6px; box-shadow: none !important;}}
button[data-testid="stBaseButton-secondary"], [data-testid="stPopover"] > div > button {{
  background: var(--bg-panel); border: 1px solid var(--border-strong); color: var(--ink-1);}}
button[data-testid="stBaseButton-secondary"]:hover {{border-color: var(--ink-3); color: var(--ink-1);}}
button:disabled {{color: var(--ink-4) !important;}}
button:focus-visible {{outline: 2px solid var(--primary) !important; outline-offset: 2px;}}

/* tab bar: four buttons drawn as full-width underlined tabs; the open one (primary) is highlighted */
.st-key-main_nav {{border-bottom: 1px solid var(--border-strong); margin: 8px 0 20px 0;}}
.st-key-main_nav [data-testid="stHorizontalBlock"] {{gap: 0 !important;}}
.st-key-main_nav [data-testid="stColumn"], .st-key-main_nav [data-testid="column"] {{padding: 0 !important; min-width: 0;}}
/* each tab fills its quarter, so the label is centred in it and the underline spans it */
.st-key-main_nav [data-testid="stElementContainer"], .st-key-main_nav .element-container,
.st-key-main_nav .stButton {{width: 100% !important; max-width: none !important;}}
.st-key-main_nav button > div {{width: 100%; justify-content: center;}}
.st-key-main_nav button, .st-key-main_nav button:hover, .st-key-main_nav button:focus, .st-key-main_nav button:active {{
  width: 100%; min-height: 52px; margin: 0 0 -1px 0; border: 0 !important; border-radius: 0 !important;
  border-bottom: 3px solid transparent !important; background: transparent !important; box-shadow: none !important;}}
.st-key-main_nav button p {{font-size: 16px; font-weight: 500; color: var(--ink-2);}}
.st-key-main_nav button:hover p {{color: var(--ink-1);}}
.st-key-main_nav button[data-testid="stBaseButton-primary"] {{border-bottom-color: var(--primary) !important;}}
.st-key-main_nav button[data-testid="stBaseButton-primary"] p {{color: var(--primary) !important; font-weight: 600;}}
.st-key-main_nav button:focus-visible {{outline: 2px solid var(--primary) !important; outline-offset: -2px;}}

/* page head: title and section counts on the left, Save Draft on the right, one line */
.st-key-page_head [data-testid="stMarkdownContainer"] {{margin-bottom: 0;}}
.st-key-page_head [data-testid="stMarkdownContainer"] > div > :last-child {{margin-bottom: 0;}}
.rd-head {{display: flex; align-items: center; gap: 28px; flex-wrap: wrap; min-height: 48px;}}
.st-key-save_draft, .st-key-save_draft .stButton {{width: 100% !important;}}
.st-key-save_draft button {{min-height: 48px; padding: 0 24px;}}
.st-key-save_draft button p {{font-size: 15px !important; font-weight: 600;}}

/* filters and switchers: quiet segmented controls */
[data-testid="stButtonGroup"] button {{font-size: 13px;}}
[data-testid="stButtonGroup"] button[data-testid="stBaseButton-segmented_controlActive"] {{background: var(--bg-selected); color: var(--ink-1);
  border-color: var(--border-strong);}}

/* banners: text first, 8% tint, 1px border, no heavy fill */
div[role="alert"] {{border-radius: 6px; border: 1px solid var(--border-hairline); color: var(--ink-1);}}
div[role="alert"]:has([data-testid="stAlertContentInfo"]) {{background: var(--banner-info);}}
div[role="alert"]:has([data-testid="stAlertContentWarning"]) {{background: var(--banner-warning); border-color: var(--warning);}}
div[role="alert"]:has([data-testid="stAlertContentError"]) {{background: var(--banner-error); border-color: var(--error);}}
div[role="alert"]:has([data-testid="stAlertContentSuccess"]) {{background: var(--banner-fresh); border-color: var(--fresh);}}
div[role="alert"] p {{font-size: 14px; color: var(--ink-1);}}

/* the note sheet: exact export text, Newsreader, copy button kept */
[class*="st-key-note_"] [data-testid="stCode"] pre, [class*="st-key-note_"] pre {{background: var(--bg-panel) !important;
  border: 1px solid var(--border-hairline); border-radius: 6px; padding: 24px 28px !important; max-width: 560px;}}
[class*="st-key-note_"] pre code, [class*="st-key-note_"] code {{font-family: var(--serif) !important; font-size: 17px !important;
  line-height: 26px !important; color: var(--ink-1) !important; white-space: pre-wrap !important; background: transparent !important;}}

/* sidebar */
[data-testid="stSidebar"] {{border-right: 1px solid var(--border-hairline);}}
[data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 {{font-size: 12px !important; font-weight: 600 !important; color: var(--ink-2);
  padding-top: 12px !important; border-top: 1px solid var(--border-hairline); margin-top: 8px;}}

/* bits used by the HTML helpers below */
.rd-brand {{font-family: var(--serif); font-size: 19px; font-weight: 600; color: var(--ink-1); line-height: 24px;}}
.rd-brand-sub {{font-size: 12px; color: var(--ink-3); margin-bottom: 8px;}}
.rd-counts {{display: flex; gap: 16px; flex-wrap: wrap; font-size: 13px; color: var(--ink-2); align-items: center;}}
.rd-counts b {{font-family: var(--mono); font-weight: 500; color: var(--ink-1); margin-left: 4px;}}
.rd-dot {{display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 6px; vertical-align: middle;}}
.rd-dot.dash {{border: 1px dashed var(--ink-3); width: 6px; height: 6px; background: transparent;}}
.rd-status {{font-size: 13px; color: var(--ink-2); line-height: 20px;}}
.rd-status b {{color: var(--ink-1); font-weight: 600;}}
.rd-status.stale, .rd-status.stale b {{color: var(--stale);}}
.rd-strip {{display: flex; border-top: 1px solid var(--border-hairline); border-bottom: 1px solid var(--border-hairline); margin: 12px 0 4px;}}
.rd-stat {{flex: 1 1 0; padding: 10px 12px; border-left: 1px solid var(--border-hairline);}}
.rd-stat:first-child {{border-left: 0; padding-left: 0;}}
.rd-stat .v {{font-family: var(--mono); font-size: 22px; line-height: 28px; color: var(--ink-1); font-variant-numeric: tabular-nums;}}
.rd-stat .l {{font-size: 12px; color: var(--ink-3); line-height: 16px;}}
.rd-insp-meta {{font-size: 12px; color: var(--ink-3); display: flex; gap: 10px; align-items: center; margin-bottom: 8px;}}
.rd-sec {{font-family: var(--mono); font-weight: 500; font-size: 12.5px;}}
.rd-insp-head {{font-family: var(--serif); font-size: 18px; line-height: 25px; font-weight: 500; color: var(--ink-1); margin: 4px 0 12px;}}
.rd-insp-label {{font-size: 12px; font-weight: 500; color: var(--ink-2); margin: 14px 0 6px;}}
.rd-ver {{border-top: 1px solid var(--border-hairline); padding: 8px 0;}}
.rd-ver .src {{font-size: 12px; color: var(--ink-2); display: flex; justify-content: space-between;}}
.rd-ver .src a {{color: var(--ink-2); text-decoration: none; font-weight: 500;}}
.rd-ver .src a:hover {{color: var(--primary); text-decoration: underline;}}
.rd-ver .src span:last-child, .rd-mono-s {{font-family: var(--mono); font-size: 12px; color: var(--ink-3);}}
.rd-ver .t {{font-family: var(--serif); font-size: 15px; line-height: 21px; color: var(--ink-1);}}
.rd-bar {{display: inline-block; width: 48px; height: 3px; background: var(--border-hairline); vertical-align: middle; margin-right: 6px;}}
.rd-bar i {{display: block; height: 3px; background: var(--ink-2);}}
.rd-link a {{color: var(--primary); font-size: 13px; text-decoration: none; font-weight: 500;}}
.rd-empty {{border: 1px dashed var(--border-strong); border-radius: 6px; padding: 28px 24px; color: var(--ink-3); font-size: 14px;
           background: transparent;}}
.rd-empty.sheet {{max-width: 560px; font-family: var(--serif); font-size: 17px; line-height: 26px;}}
.rd-dup {{border: 1px solid var(--border-hairline); border-left: 3px solid var(--stale); border-radius: 6px; padding: 10px 14px;
         background: var(--bg-panel); margin: 4px 0;}}
.rd-dup .m {{font-family: var(--mono); font-size: 12px; color: var(--stale);}}
.rd-dup .t {{font-family: var(--serif); font-size: 15px; line-height: 21px; color: var(--ink-1); margin-top: 4px;}}
.rd-dup .pair {{display: grid; grid-template-columns: 1fr 1fr; gap: 16px;}}
.rd-dup .pair .t + .t {{border-left: 1px solid var(--border-hairline); padding-left: 16px;}}
.rd-dup .t span {{font-family: var(--sans); font-size: 12px; color: var(--ink-3);}}
.rd-summary {{font-size: 14px; color: var(--ink-2); line-height: 20px; display: flex; flex-direction: column; gap: 8px;}}
.rd-summary div {{display: flex; justify-content: space-between; align-items: center;}}
.rd-summary b {{font-family: var(--mono); font-size: 12.5px; font-weight: 400; color: var(--ink-1); font-variant-numeric: tabular-nums;}}
.rd-summary .rd-dot {{width: 8px; height: 8px; margin-right: 8px;}}

/* export: check line, note sheet, side card */
.rd-check {{display: flex; align-items: center; gap: 8px; font-size: 14px; color: var(--fresh); margin: 4px 0 8px;}}
.rd-check .rd-dot {{width: 8px; height: 8px; margin: 0; background: var(--fresh);}}
.rd-sheet {{width: 100%; max-width: 560px; background: var(--bg-panel); border: 1px solid var(--border-hairline); border-radius: 6px;
           padding: 24px; font-family: var(--serif); font-size: 17px; line-height: 26px; color: var(--ink-1);}}
.rd-sheet p {{margin: 0; padding: 0;}}
.rd-sheet .title {{margin-bottom: 24px;}}
.rd-sheet .head {{font-weight: 600; margin-top: 12px;}}
.rd-sheet .title + .head {{margin-top: 0;}}
.rd-sheet .link {{font-family: var(--mono); font-size: 12.5px; line-height: 16px; color: var(--ink-2); margin: 2px 0 12px;
                 word-break: break-all;}}
.st-key-card_export {{max-width: 420px;}}
.rd-cap-rule {{border-top: 1px solid var(--border-hairline); padding-top: 16px; margin: 8px 0 4px; font-size: 12px;
              line-height: 16px; color: var(--ink-2);}}
</style>"""


def brand_html() -> str:
    return '<div class="rd-brand">Daily Rundown Engine</div><div class="rd-brand-sub">NSE/BSE Derivatives Desk</div>'


def title_html(text: str) -> str:
    return f'<h1 class="rd-title">{escape(text)}</h1>'


def counts_html(counts: dict, uncategorised: int, mode: str) -> str:
    parts = [f'<span><i class="rd-dot" style="background:{accent(s, mode)}"></i>{escape(s)}<b>{n}</b></span>'
             for s, n in counts.items()]
    parts.append(f'<span><i class="rd-dot dash"></i>Uncategorised<b>{uncategorised}</b></span>')
    return f'<div class="rd-counts">{"".join(parts)}</div>'


def status_html(text_bold: str, rest: str, kind: str, mode: str) -> str:
    """One status line with a 6px dot. kind: fresh, stale or none."""
    t = TOKENS[mode_of(mode)]
    colour = {"fresh": t["fresh"], "stale": t["stale"]}.get(kind, t["ink-3"])
    cls = "rd-status stale" if kind == "stale" else "rd-status"
    bold = f"<b>{escape(text_bold)}</b> " if text_bold else ""
    return f'<div class="{cls}"><i class="rd-dot" style="background:{colour}"></i>{bold}{escape(rest)}</div>'


def stat_strip_html(stats) -> str:
    """stats: (label, value, help) tuples; help shows on hover."""
    cells = "".join(f'<div class="rd-stat" title="{escape(h, quote=True)}"><div class="v">{escape(v)}</div>'
                    f'<div class="l">{escape(lab)}</div></div>' for lab, v, h in stats)
    return f'<div class="rd-strip">{cells}</div>'


def relevance_html(score) -> str:
    if score is None:
        return '<span class="rd-mono-s">n/a</span>'
    w = max(0, min(48, round(48 * float(score))))
    return f'<span class="rd-bar"><i style="width:{w}px"></i></span><span class="rd-mono-s">{float(score):.2f}</span>'


def inspector_html(x: dict, tier_name: str, reason: str, published, mode: str) -> str:
    """Read-only view of one candidate and every grouped version of it."""
    sec = x.get("section") or "Uncategorised"
    sec_txt = "Uncategorised" if sec not in ("ECO", "INT", "IND", "QUA") else sec
    meta = (f'<span class="rd-sec" style="color:{accent(sec, mode)}">{escape(sec_txt)}</span>'
            f'<span>{relevance_html(x.get("relevance"))}</span>')
    if x.get("fno_symbol"):
        meta += f'<span class="rd-mono-s">F&amp;O {escape(x["fno_symbol"])}</span>'
    out = [f'<div class="rd-insp-meta">{meta}</div>', f'<div class="rd-insp-head">{escape(x.get("title", ""))}</div>']
    versions = [x] + list(x.get("versions", []))
    out.append(f'<div class="rd-insp-label">Grouped Versions ({len(versions)} source{"s" if len(versions) != 1 else ""})</div>')
    for v in versions:
        href = safe_url(v.get("url", ""))
        src = escape(v.get("source", ""))
        src = f'<a href="{href}" target="_blank" rel="noopener noreferrer">{src}</a>' if href else src
        paywall = " · Paywalled" if v.get("paywalled") else ""
        out.append(f'<div class="rd-ver"><div class="src"><span>{src}{paywall}</span><span>{escape(published(v))}</span></div>'
                   f'<div class="t">{escape(v.get("title", ""))}</div></div>')
    out.append(f'<div class="rd-insp-label">Suggested Tier</div><div class="rd-status">{escape(tier_name)}</div>')
    if reason:
        out.append(f'<div class="rd-insp-label">Hidden Because</div><div class="rd-status">{escape(reason)}</div>')
    href = safe_url(x.get("url", ""))
    if href:
        out.append(f'<div class="rd-link" style="margin-top:14px"><a href="{href}" target="_blank" rel="noopener noreferrer">Open Source ↗</a></div>')
    return "".join(out)


def empty_html(text: str, sheet: bool = False) -> str:
    return f'<div class="rd-empty{" sheet" if sheet else ""}">{escape(text)}</div>'


def dup_html(score: float, left: str, left_src: str, right: str, right_src: str) -> str:
    return (f'<div class="rd-dup"><div class="m">{score:.0%} match</div><div class="pair">'
            f'<div class="t">{escape(left)} <span>· {escape(left_src)}</span></div>'
            f'<div class="t">{escape(right)} <span>· {escape(right_src)}</span></div></div></div>')


def summary_html(counts: dict, mode: str) -> str:
    rows = "".join(f'<div><span><i class="rd-dot" style="background:{accent(s, mode)}"></i>{escape(s)}</span><b>{n}</b></div>'
                   for s, n in counts.items())
    return f'<div class="rd-summary">{rows}</div>'


def check_html(text: str) -> str:
    """Quiet pass line: green text with a dot after it, as in the Export mockup."""
    return f'<div class="rd-check"><span>{escape(text)}</span><i class="rd-dot"></i></div>'


def caption_rule_html(text: str) -> str:
    return f'<p class="rd-cap-rule">{escape(text)}</p>'


def note_sheet_html(text: str) -> str:
    """The exported note as a reading sheet, built from the exact export text.

    render_clean() writes: title, blank line, then per section a heading, headline/link pairs and a
    blank line. So: first line is the title, a line after a blank is a heading, http(s) lines are links.
    """
    out, after_blank = [], False
    for i, line in enumerate(text.rstrip("\n").split("\n")):
        if i == 0:
            out.append(f'<p class="title">{escape(line)}</p>')
        elif not line.strip():
            after_blank = True
        elif after_blank:
            out.append(f'<p class="head">{escape(line)}</p>')
            after_blank = False
        elif line.startswith(("http://", "https://")):
            out.append(f'<p class="link">{escape(line)}</p>')
        else:
            out.append(f'<p class="hl">{escape(line)}</p>')
    return f'<article class="rd-sheet">{"".join(out)}</article>'
