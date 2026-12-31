"""Runs the whole of app.py against a stand-in `streamlit` module, once per tab and state.

Catches what unit tests cannot: names used before they exist, indentation slips, and
code paths that crash with no fetched list, no headlines, flagged headlines or a valid note.
It does not check how anything looks.
"""
import runpy
import sys
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent


class Rerun(Exception):
    pass


class Stop(Exception):
    pass


class State(dict):
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError as exc:
            raise AttributeError(k) from exc

    def __setattr__(self, k, v):
        self[k] = v

    def __delattr__(self, k):
        del self[k]


class _Ctx:
    """Any block or column: a context manager that also has every st.* call."""
    def __init__(self, st):
        self._st = st

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __getattr__(self, name):
        return getattr(self._st, name)


class _Anything:
    def __getattr__(self, name):
        return lambda *a, **k: {"kind": name, "args": a, "kwargs": k}


def make_streamlit(state, pressed=(), editor_hook=None):
    st = types.ModuleType("streamlit")
    st.session_state = state
    st.secrets = {}
    st.query_params = {}
    st.context = types.SimpleNamespace(theme=types.SimpleNamespace(type="light"))
    st.column_config = _Anything()
    st.calls = []

    def record(name):
        def f(*a, **k):
            st.calls.append((name, a, k))
        return f

    for name in ("set_page_config", "markdown", "caption", "title", "header", "subheader", "write", "info",
                 "warning", "error", "success", "code", "dataframe", "metric", "html"):
        setattr(st, name, record(name))

    def cache(*a, **k):
        if a and callable(a[0]) and not k:
            return a[0]
        return lambda f: f
    st.cache_resource = st.cache_data = cache

    def ctx(*a, **k):
        return _Ctx(st)
    st.container = st.expander = st.popover = st.spinner = st.empty = ctx
    st.sidebar = _Ctx(st)

    def columns(spec, **k):
        n = spec if isinstance(spec, int) else len(spec)
        return [_Ctx(st) for _ in range(n)]
    st.columns = columns

    class _Bar:
        def progress(self, *a, **k):
            pass

        def empty(self):
            pass
    st.progress = lambda *a, **k: _Bar()

    def keyed(default):
        def f(label, *a, key=None, value=None, **k):
            v = state.get(key, value if value is not None else default) if key else (value if value is not None else default)
            if key:
                state[key] = v
            return v
        return f
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    st.date_input = keyed(today)
    st.time_input = keyed(None)
    st.text_input = keyed("")
    st.text_area = keyed("")
    st.number_input = keyed(1)
    st.toggle = keyed(False)
    st.file_uploader = lambda *a, **k: None
    st.download_button = lambda *a, **k: False

    def button(label, *a, key=None, **k):
        return (key or label) in pressed and not k.get("disabled")
    st.button = button

    def selectbox(label, options, index=0, key=None, **k):
        options = list(options)
        return options[index] if options else None
    st.selectbox = selectbox

    def segmented_control(label, options, default=None, key=None, **k):
        options = list(options)
        v = state.get(key, default) if key else default
        if key:
            state[key] = v
        for item in options:          # format_func must work for every option
            if k.get("format_func"):
                k["format_func"](item)
        return v
    st.segmented_control = segmented_control

    def data_editor(df, *a, **k):
        st.calls.append(("data_editor", (df,), k))
        out = df.copy()
        return editor_hook(out, k.get("key", "")) if editor_hook else out
    st.data_editor = data_editor

    def rerun():
        raise Rerun()

    def stop():
        raise Stop()
    st.rerun, st.stop = rerun, stop

    comps = types.ModuleType("streamlit.components")
    v1 = types.ModuleType("streamlit.components.v1")
    v1.declare_component = lambda *a, **k: (lambda **kw: None)
    comps.v1 = v1
    return st, {"streamlit": st, "streamlit.components": comps, "streamlit.components.v1": v1}


def run_app(monkeypatch, tmp_path, state, pressed=(), editor_hook=None):
    st, mods = make_streamlit(state, pressed, editor_hook)
    for name, mod in mods.items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.chdir(tmp_path)                 # LocalStore writes to ./.local_data here
    monkeypatch.syspath_prepend(str(ROOT))
    try:
        runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
    except Rerun:
        pass
    return st


def candidates_file():
    lead = {"title": "SEBI proposes tighter disclosure norms for index derivatives", "url": "https://example.com/a",
            "source": "Business Standard", "group": "All sections", "published_ist": "2026-10-12T16:48:00+05:30",
            "section": "IND", "tier": "regulators_markets", "fno_symbol": "", "relevance": 0.93, "flags": [],
            "versions": [{"title": "SEBI plans stricter index derivative disclosures", "url": "https://example.com/b",
                          "source": "Mint", "published_ist": "2026-10-12T17:05:00+05:30", "paywalled": False}]}
    noise = {"title": "Top 5 stocks to buy this week", "url": "https://example.com/c", "source": "Moneycontrol",
             "group": "All sections", "published_ist": None, "section": "IND", "tier": "other", "fno_symbol": "",
             "relevance": None, "hidden": "investment_call", "flags": []}
    return {"counts": {"sources": 17, "sources_failed": 0, "read": 1612, "in_window": 517, "stories": 138,
                       "hidden": 331, "grouped_away": 48, "outside_window": 1000, "sent_recently": 0,
                       "duplicate_link": 7, "video_or_live": 0, "no_time": 0},
            "window_start": "2026-10-12T09:00:00+05:30", "window_end": "2026-10-13T06:00:00+05:30",
            "errors": [{"source": "CNBC", "route": "feed", "reason": "timed out"}],
            "sources_report": [{"source": "Mint", "group": "All sections", "route": "feed", "read": 120}],
            "candidates": [lead, noise], "fetched_by": "Tester", "fetched_at": "2026-10-13T05:42+05:30"}


def base_state(**extra):
    s = State(day=datetime.now(ZoneInfo("Asia/Kolkata")).date())
    s.update(extra)
    s.setdefault("rundown_items", [])
    return s


TABS = ["Fetch and Add", "Review", "Order", "Export"]


@pytest.mark.parametrize("tab", TABS)
def test_every_tab_runs_with_nothing_loaded(monkeypatch, tmp_path, tab):
    st = run_app(monkeypatch, tmp_path, base_state(nav=tab, candidates=None))
    text = " ".join(str(a[0]) for n, a, _ in st.calls if a)
    assert "Traceback" not in text


@pytest.mark.parametrize("tab", TABS)
def test_every_tab_runs_with_data(monkeypatch, tmp_path, tab):
    from core.models import Item
    items = [
        Item("https://example.com/x", "Tata Motors Q2 deliveries rise 4%", "https://tinyurl.com/aa1", section="IND",
             tier="other", include=True),
        Item("https://example.com/y", "Tata Motors Q2 deliveries rise 4 per cent", "https://tinyurl.com/aa2",
             section="IND", tier="other"),
        Item("https://example.com/z", "", "https://tinyurl.com/aa3", flags=["action_required"]),
        Item("https://example.com/w", "RBI keeps repo rate unchanged", "https://tinyurl.com/aa4", section="ECO",
             tier="rbi_liquidity", flags=["low_confidence"]),
    ]
    state = base_state(nav=tab, candidates=candidates_file(), rundown_items=items,
                       picked={"https://example.com/a"}, inspect="https://example.com/b")
    st = run_app(monkeypatch, tmp_path, state)
    if tab == TABS[0]:
        html = " ".join(str(a[0]) for n, a, _ in st.calls if n == "markdown" and a)
        assert "Story Inspector" in html and "Grouped Versions (2 sources)" in html
        assert "Fetched by Tester" in html
    if tab == TABS[1]:
        html = " ".join(str(a[0]) for n, a, _ in st.calls if n == "markdown" and a)
        assert "Possible Duplicates" in html and "Keep" not in html   # buttons are widgets, not markdown
        editors = [a[0] for n, a, _ in st.calls if n == "data_editor"]
        assert editors and editors[0].iloc[0]["headline"] == ""       # action_required pinned first
    if tab == TABS[3]:
        assert any(n == "error" and "Fix these" in str(a[0]) for n, a, _ in st.calls)   # uncategorised + empty


def test_export_valid_note_shows_title_and_sections(monkeypatch, tmp_path):
    from core.models import Item
    items = [Item("https://example.com/w", "RBI keeps repo rate unchanged", "https://tinyurl.com/aa4",
                  section="ECO", tier="rbi_liquidity")]
    st = run_app(monkeypatch, tmp_path, base_state(nav=TABS[3], rundown_items=items, candidates=None))
    codes = [a[0] for n, a, _ in st.calls if n == "code"]
    assert codes and codes[0].startswith("Daily Rundown: ") and "ECONOMY & CURRENT AFFAIRS:" in codes[0]
    html = " ".join(str(a[0]) for n, a, _ in st.calls if n == "markdown" and a)
    assert "All checks passed." in html and 'class="rd-sheet"' in html and 'class="link">https://tinyurl.com/aa4' in html


def test_finalise_still_saves_history(monkeypatch, tmp_path):
    from core.models import Item
    items = [Item("https://example.com/w", "RBI keeps repo rate unchanged", "https://tinyurl.com/aa4",
                  section="ECO", tier="rbi_liquidity")]
    st = run_app(monkeypatch, tmp_path, base_state(nav=TABS[3], rundown_items=items, candidates=None),
                 pressed={"Finalise and Save"})
    html = " ".join(str(a[0]) for n, a, _ in st.calls if n == "markdown" and a)
    assert "Saved 1 headlines to past rundowns" in html
    history = list(tmp_path.rglob("history.csv"))
    assert history and "RBI keeps repo rate unchanged" in history[0].read_text(encoding="utf-8")


def test_tab_bar_highlights_only_the_open_tab(monkeypatch, tmp_path):
    seen = {}
    st, mods = make_streamlit(base_state(nav="Order", candidates=None))
    real = st.button

    def button(label, *a, key=None, **k):
        if key and key.startswith("tab_"):
            seen[label] = k.get("type")
        return real(label, *a, key=key, **k)
    st.button = button
    for name, mod in mods.items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(ROOT))
    runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
    assert seen == {"Fetch and Add": "secondary", "Review": "secondary", "Order": "primary", "Export": "secondary"}


def test_save_draft_with_nothing_added_shows_an_error(monkeypatch, tmp_path):
    st = run_app(monkeypatch, tmp_path, base_state(nav="Export", candidates=None), pressed={"save_draft"})
    assert any(n == "error" and "Nothing to save yet" in str(a[0]) for n, a, _ in st.calls)
    assert not list(tmp_path.rglob("drafts/*"))


def test_no_tab_hopping_buttons(monkeypatch, tmp_path):
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "Go to Fetch and Add" not in src


def test_old_numbered_tab_name_falls_back_to_first_tab(monkeypatch, tmp_path):
    state = base_state(nav="3. Order", candidates=None)
    run_app(monkeypatch, tmp_path, state)
    assert state["nav"] == "Fetch and Add"


def test_keep_left_excludes_the_other_headline(monkeypatch, tmp_path):
    from core.models import Item
    a = Item("https://example.com/x", "Tata Motors Q2 deliveries rise 4%", "https://tinyurl.com/aa1", section="IND")
    b = Item("https://example.com/y", "Tata Motors Q2 deliveries rise 4 per cent", "https://tinyurl.com/aa2",
             section="IND")
    state = base_state(nav=TABS[1], rundown_items=[a, b], candidates=None)
    run_app(monkeypatch, tmp_path, state, pressed={f"dupL_{a.id}_{b.id}", f"dupL_{b.id}_{a.id}"})
    assert a.include and not b.include


def _eco_items():
    from core.models import Item
    return [Item(f"https://example.com/{n}", h, f"https://tinyurl.com/o{n}", section="ECO", tier="macro_data", position=n)
            for n, h in enumerate(["CPI eases in November", "WPI eases to 1.9%", "Trade deficit hits record"], 1)]


def test_order_move_applies_after_the_list_reloads(monkeypatch, tmp_path):
    """The bug: after a reload the drag list restarted its counter, so the next moves were ignored."""
    import core.order_widget as ow
    a, b, c = _eco_items()
    sent = {"nonce": "lr2k1-1-abc123", "order": [c.id, a.id, b.id],
            "tiers": {a.id: "macro_data", b.id: "macro_data", c.id: "macro_data"}, "selected": c.id}
    monkeypatch.setattr(ow, "_component", lambda **kw: sent)
    state = base_state(nav="Order", rundown_items=[a, b, c], candidates=None,
                       order_nonce={"order_ECO_0": "lr2k0-5-zzz999"})     # an earlier change, before the reload
    run_app(monkeypatch, tmp_path, state)
    assert (c.position, a.position, b.position) == (1, 2, 3)
    assert state["order_nonce"]["order_ECO_0"] == sent["nonce"]


def test_order_same_change_is_not_applied_twice_or_to_other_headlines(monkeypatch, tmp_path):
    import core.order_widget as ow
    a, b, c = _eco_items()
    stale = {"nonce": "t-1", "order": [c.id, a.id, b.id], "tiers": {}, "selected": None}
    monkeypatch.setattr(ow, "_component", lambda **kw: stale)
    state = base_state(nav="Order", rundown_items=[a, b, c], candidates=None, order_nonce={"order_ECO_0": "t-1"})
    run_app(monkeypatch, tmp_path, state)
    assert (a.position, b.position, c.position) == (1, 2, 3)          # already applied: ignored
    wrong = {"nonce": "t-2", "order": [c.id, a.id], "tiers": {}, "selected": None}   # not this section's list
    monkeypatch.setattr(ow, "_component", lambda **kw: wrong)
    run_app(monkeypatch, tmp_path, state)
    assert (a.position, b.position, c.position) == (1, 2, 3)


def test_review_section_boxes_work_like_radio_buttons(monkeypatch, tmp_path):
    a, b, c = _eco_items()
    def tick_int_on_first_row(df, key):
        if key.startswith("review_"):
            df.loc[a.id, "INT"] = True                 # one click; ECO is still ticked in that row
            df.loc[b.id, "ECO"] = False                # unticking alone is undone
        return df
    state = base_state(nav="Review", rundown_items=[a, b, c], candidates=None, review_filter="All")
    st = run_app(monkeypatch, tmp_path, state, editor_hook=tick_int_on_first_row)
    assert a.section == "INT" and b.section == "ECO" and c.section == "ECO"
    df = [a_[0] for n, a_, _ in st.calls if n == "data_editor"][0]
    assert {"ECO", "INT", "IND", "QUA"} <= set(df.columns) and "section" not in df.columns
    assert df.columns.get_loc("QUA") < df.columns.get_loc("headline")   # boxes sit before the headline
