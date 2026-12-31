"""Daily Rundown Engine – Streamlit front end.

Flow: 1 Fetch and Add -> 2 Review -> 3 Order -> 4 Export. Reference data lives
in the sidebar and in the repo's data branch, so it is loaded every session.
All logic lives in core/; this file only wires it to the UI.
Nothing here sends email or messages: the export is copied into the Apps Script by hand.

UI conventions
- Title Case for labels, headings, tabs and buttons; sentence case for help
  text, captions and messages. Section codes stay in capitals.
- One primary button per card (its main action); every other button secondary.
- Buttons fill their column, so rows of controls line up on one grid.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from core.order_widget import order_list
from core import records, ui
from core.classify import classify
from core.config import all_sections, load_config, tiers_for
from core.fno import FnoMatcher, parse_aliases_csv, parse_fno_csv
from core.models import UNCATEGORIZED, Item
from core.ordering import (apply_positions, grouped_by_position, move_to_position, normalize_sections,
                           standard_order, tier_label)
from core.pipeline import build_items, parse_urls, refresh_duplicate_flags
from core.quarter import quarter_label
from core.relevance import REASON_LABELS, RelevanceModel, apply_noise
from core.render import render_clean, render_reference, section_heading
from core.sources import fetch_candidates
from core.store import ConflictError, GitHubStore, LocalStore, StoreError
from core.validate import validate
from core.window import closed_reason, default_window, fetch_age, holiday_years

st.set_page_config(page_title="Daily Rundown Engine", layout="wide")
CFG = load_config()
TZ = ZoneInfo(CFG["app"]["timezone"])
DATA = CFG["storage"]["data_dir"]
SECTIONS = all_sections(CFG)
ALL_TIERS = sorted({t for s in SECTIONS for t in tiers_for(CFG, s)})
META_PATH = f"{DATA}/reference_meta.json"
NOT_PICKED_PATH = f"{DATA}/not_picked.csv"        # candidates shown but not picked; teaches relevance
NOT_PICKED_COLS = ["date", "headline", "source"]
DEFAULT_USER = CFG["app"].get("default_user") or CFG["app"]["users"][0]

# Look and feel from DESIGN.md (core/ui.py). Colours for widgets come from .streamlit/config.toml;
# the stylesheet adds fonts, hairlines and the pieces Streamlit has no setting for.
try:
    MODE = ui.mode_of(st.context.theme.type)   # "light" or "dark", as chosen in the app menu
except Exception:
    MODE = "light"
st.markdown(ui.stylesheet(MODE), unsafe_allow_html=True)


def secret(name, default=""):
    try:
        return st.secrets.get(name, default) or default
    except Exception:  # no secrets file at all (local run)
        return default


@st.cache_resource(show_spinner=False)
def get_store(token, repo, branch):
    # Arguments are the cache key: changing a secret builds a fresh store.
    if not token:
        store = LocalStore(".local_data")
        store.ensure_branch()
        return store, False
    store = GitHubStore(repo, branch, token)
    store.ensure_branch()
    return store, True


try:
    STORE, ON_GITHUB = get_store(
        secret("GITHUB_TOKEN"), secret("GITHUB_REPO"),
        secret("DATA_BRANCH", CFG["storage"]["data_branch"]),
    )
except StoreError as exc:
    st.error(f"Cannot reach the GitHub data branch: {exc}")
    st.stop()


# ---------------------------------------------------------------- state
ss = st.session_state
for _k in [k for k in ss if str(k).startswith(("win_", "show_hidden_", "cand_filter_", "order_sec_", "review_filter"))]:
    ss[_k] = ss[_k]   # Streamlit drops a widget's value when the widget is not drawn; this keeps it
ss.setdefault("rundown_items", [])  # list[Item]; not "items" – that name is a SessionState method
ss.setdefault("shas", {})           # path -> last-seen sha
ss.setdefault("ver", 0)             # bump to reset editors after outside changes
ss.setdefault("messages", [])
ss.setdefault("conflict", None)
ss.setdefault("ref_key", 0)
ss.setdefault("picked", set())      # candidate links ticked, kept across filters
ss.setdefault("order_nonce", {})
ss.setdefault("order_sel", None)
ss.setdefault("editing_user", False)
if "user" not in ss:
    ss.user = (st.query_params.get("user") or "").strip() or DEFAULT_USER


def bump():
    ss.ver += 1


def read(path):
    text, sha = STORE.read_text(path)
    ss.shas[path] = sha
    return text


def write(path, text, message, force=False):
    sha = ss.shas.get(path)
    if force:
        _, sha = STORE.read_text(path)
    ss.shas[path] = STORE.write_text(path, text, message, sha)


def append_style_write(path, transform, message):
    """Read fresh, transform, write; one retry if someone wrote in between."""
    for attempt in range(2):
        text, sha = STORE.read_text(path)
        try:
            ss.shas[path] = STORE.write_text(path, transform(text), message, sha)
            return
        except ConflictError:
            if attempt:
                raise


def note_update(name, user, rows):
    """Record who updated a reference file and when."""
    def t(text):
        meta = json.loads(text) if text else {}
        meta[name] = {"updated_at": datetime.now(TZ).isoformat(timespec="minutes"), "updated_by": user, "rows": rows}
        return json.dumps(meta, indent=1)
    append_style_write(META_PATH, t, f"Reference data note: {name}")


@st.cache_data(ttl=600, show_spinner=False)
def reference_data(refresh_key: int):
    history_text = STORE.read_text(f"{DATA}/history.csv")[0] or ""
    fno_text = STORE.read_text(f"{DATA}/fno_symbols.csv")[0] or ""
    alias_text = STORE.read_text(f"{DATA}/company_aliases.csv")[0] or ""
    meta_text = STORE.read_text(META_PATH)[0]
    not_picked_text = STORE.read_text(NOT_PICKED_PATH)[0] or ""
    return {
        "not_picked": records.read_csv(not_picked_text or None),
        "history": records.read_csv(history_text or None), "history_text": history_text,
        "fno": parse_fno_csv(fno_text) if fno_text else {}, "fno_text": fno_text,
        "aliases": parse_aliases_csv(alias_text), "alias_text": alias_text,
        "meta": json.loads(meta_text) if meta_text else {},
    }


REF = reference_data(ss.ref_key)
HISTORY, FNO_SYMBOLS, ALIASES = REF["history"], REF["fno"], REF["aliases"]
MATCHER = FnoMatcher(FNO_SYMBOLS, ALIASES) if FNO_SYMBOLS else None


@st.cache_resource(show_spinner=False)
def relevance_model(refresh_key: int):
    seed = records.read_csv((Path(__file__).parent / "seed" / "not_picked_seed.csv").read_text(encoding="utf-8"))
    picked = [r.get("clean_headline") or r.get("headline") or "" for r in HISTORY]
    skipped = [r["headline"] for r in REF["not_picked"]] + [r["headline"] for r in seed]
    return RelevanceModel(picked, skipped)


RELEVANCE = relevance_model(ss.ref_key)


def updated_caption(name):
    m = REF["meta"].get(name)
    return f"Updated {m['updated_at'][:10]} {m['updated_at'][11:16]} by {m['updated_by']}." if m else "Update date not recorded."


def fmt_dt(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%a %d %b, %H:%M") if iso else "–"


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown(ui.brand_html(), unsafe_allow_html=True)
    st.subheader("Rundown")
    st.caption("Prepared By")
    if not ss.editing_user:
        u_l, u_r = st.columns([3, 2], vertical_alignment="center")
        u_l.markdown(f"**{ss.user}**")
        if u_r.button("Change User"):
            ss.editing_user = True
            st.rerun()
    else:
        new_name = st.text_input("Your Name", value="" if ss.user == DEFAULT_USER else ss.user,
                                 placeholder="First and last name")
        n_l, n_r = st.columns(2)
        if n_l.button("Save", type="primary", disabled=not new_name.strip()):
            ss.user, ss.editing_user = new_name.strip(), False
            if ss.user == DEFAULT_USER:
                st.query_params.pop("user", None)
            else:
                st.query_params["user"] = ss.user   # bookmark this link to open the app under this name
            st.rerun()
        if n_r.button("Cancel"):
            ss.editing_user = False
            st.rerun()
        if ss.user != DEFAULT_USER and st.button(f"Switch Back to {DEFAULT_USER}"):
            ss.user, ss.editing_user = DEFAULT_USER, False
            st.query_params.pop("user", None)
            st.rerun()
    user = ss.user

    day = st.date_input("Rundown Date", value=datetime.now(TZ).date(), format="DD/MM/YYYY")
    if ss.get("day") != day:
        ss.day, ss["rundown_items"], ss.messages, ss.conflict = day, [], [], None
        ss.picked, ss.order_sel = set(), None
        for k in ("draft_meta", "quarter_loaded", "candidates", "confirm_clear", "inspect", "review_filter", "dup_kept"):
            ss.pop(k, None)
        bump()
    default_q = ss.get("quarter_loaded") or quarter_label(day, CFG["quarter"]["year_style"])
    quarter = st.text_input("Results Quarter", value=default_q,
                            help="Used in the heading 'QUARTERLY RESULTS - <quarter>'.")

    st.subheader("Draft")
    dpath = records.draft_path(DATA, day)
    if "draft_meta" not in ss:
        text = read(dpath)
        ss.draft_meta = records.load_draft(text) if text else None
    meta = ss.draft_meta
    if meta:
        state = "Finalised" if meta.get("finalised") else "Draft"
        st.caption(f"{state} saved by {meta['saved_by']} at {meta['saved_at'][11:16]} IST, {len(meta['items'])} headlines.")
        if st.button("Load Saved Version"):
            ss["rundown_items"] = [Item.from_dict(it.to_dict()) for it in meta["items"]]
            if meta.get("quarter_label"):
                ss.quarter_loaded = meta["quarter_label"]
            bump()
            st.rerun()
    else:
        st.caption("Nothing saved for this date yet.")
    if st.button("Check for a Newer Save", help="See whether a colleague has saved this date since you opened it."):
        ss.pop("draft_meta", None)
        st.rerun()
    if ss.conflict:
        st.warning("Someone else saved this date after you loaded it.")
        c1, c2 = st.columns(2)
        if c1.button("Load Theirs"):
            ss.pop("draft_meta", None)
            ss.conflict = None
            st.rerun()
        if c2.button("Overwrite"):
            write(dpath, ss.conflict, f"Draft {day} by {user} (overwrite)", force=True)
            ss.draft_meta, ss.conflict = records.load_draft(ss.conflict), None
            st.success("Overwritten.")

    st.subheader("Reference Data")
    st.caption("Stored in the repo and loaded automatically. Replace a file only when it changes.")

    with st.expander(f"F&O List · {len(FNO_SYMBOLS)} symbols"):
        st.caption(updated_caption("fno_symbols.csv"))
        if REF["fno_text"]:
            st.download_button("Download", REF["fno_text"], "fno_symbols.csv", key="dl_fno")
        up = st.file_uploader("Replace With NSE Lot Size File (CSV)", type="csv", key="fno_up")
        if up is not None:
            try:
                syms = parse_fno_csv(up.getvalue().decode("utf-8-sig"))
                st.caption(f"{len(syms)} symbols found, e.g. {', '.join(list(syms)[:6])}.")
                if st.button("Save F&O List", type="primary"):
                    body = records.write_csv([{"symbol": k, "name": v} for k, v in sorted(syms.items())],
                                             ["symbol", "name"])
                    append_style_write(f"{DATA}/fno_symbols.csv", lambda _t: body, f"F&O list update by {user}")
                    note_update("fno_symbols.csv", user, len(syms))
                    ss.ref_key += 1
                    st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    days_in_history = len({r["date"] for r in HISTORY})
    with st.expander(f"Past Rundowns · {len(HISTORY):,} headlines"):
        st.caption(f"{days_in_history} days. Updated automatically each time a rundown is finalised. "
                   + updated_caption("history.csv"))
        if REF["history_text"]:
            st.download_button("Download", REF["history_text"], "history.csv", key="dl_hist")
        hist_up = st.file_uploader("Merge a Labelled CSV", type="csv", key="hist_up",
                                   help="Replaces the dates the file contains; other dates are kept.")
        if hist_up is not None:
            rows = records.read_csv(hist_up.getvalue().decode("utf-8-sig"))
            new_days = {r["date"] for r in rows}
            st.caption(f"{len(rows)} rows across {len(new_days)} days.")
            if st.button("Merge Into Past Rundowns", type="primary"):
                def merge(text):
                    keep = [r for r in records.read_csv(text) if r.get("date") not in new_days]
                    return records.write_csv(keep + rows, records.HISTORY_COLS)
                append_style_write(f"{DATA}/history.csv", merge, f"History import by {user}")
                note_update("history.csv", user, None)
                ss.ref_key += 1
                st.rerun()

    with st.expander(f"Company Aliases · {len(ALIASES)} entries"):
        st.caption("Short names used in headlines, one per line: alias,symbol (e.g. M&M Fin,M&MFIN).")
        starter = (Path(__file__).parent / "seed" / "company_aliases.csv").read_text(encoding="utf-8")
        if not REF["alias_text"]:
            st.caption("No aliases saved yet. The starter list is not active until you save it.")
        alias_body = st.text_area("Aliases", value=REF["alias_text"] or starter, height=180,
                                  label_visibility="collapsed")
        if st.button("Save Aliases", type="primary"):
            append_style_write(f"{DATA}/company_aliases.csv", lambda _t: alias_body, f"Aliases update by {user}")
            note_update("company_aliases.csv", user, None)
            ss.ref_key += 1
            st.rerun()

    if st.button("Reload Reference Data"):
        ss.ref_key += 1
        st.rerun()

    st.subheader("Holidays")
    years = holiday_years(CFG)
    st.caption(f"NSE holidays loaded for {', '.join(map(str, sorted(years))) or 'no year'}. "
               f"Source: {CFG['holidays']['source']}.")
    if day.year not in years:
        st.warning(f"No NSE holidays for {day.year} in the config yet. Add them from NSE's circular.")

    if not ON_GITHUB:
        st.warning("Local mode: GITHUB_TOKEN not set, nothing is saved to GitHub.")
    if not FNO_SYMBOLS:
        st.warning("F&O list missing. QUA cannot be assigned without it.")
    if not HISTORY:
        st.warning("No past rundowns loaded, so headlines cannot be categorised yet.")

items: list[Item] = ss["rundown_items"]


# ---------------------------------------------------------------- helpers
def run_classify(targets: list[Item]):
    if not targets:
        return
    for e in classify(targets, CFG, HISTORY, fno_loaded=bool(FNO_SYMBOLS)):
        ss.messages.append(("error", e))


def reset_order():
    apply_positions(standard_order(items, CFG), suggested=True)


def recent():
    return records.recent_urls(HISTORY, day, int(CFG["app"]["recent_days_for_repeat_check"]))


def add_entries(entries):
    bar = st.progress(0.0, text="Shortening links…")
    new, notes = build_items(entries, items, CFG, MATCHER, recent(),
                             progress=lambda n, t: bar.progress(n / t, text=f"{n} of {t}"))
    bar.empty()
    items.extend(new)
    for n in notes:
        ss.messages.append(("warning", n))
    run_classify([it for it in new if it.headline])
    refresh_duplicate_flags(items, CFG)
    reset_order()
    ss.messages.append(("info", f"Added {len(new)} of {len(entries)} headlines. Order reset to the standard order."))
    if new:
        ss.nav_next = TABS[1]
    bump()


def save_draft():
    body = records.dump_draft(items, day, user, datetime.now(TZ), quarter)
    try:
        write(dpath, body, f"Draft {day} by {user}")
        ss.draft_meta = records.load_draft(body)
        ss.messages.append(("success", "Draft saved."))
    except ConflictError:
        ss.conflict = body


# ---------------------------------------------------------------- header
counts = {s: sum(1 for it in items if it.include and it.section == s) for s in SECTIONS}
uncategorised = sum(1 for it in items if it.include and it.section == UNCATEGORIZED)
with st.container(key="page_head"):
    head_l, head_r = st.columns([7.4, 1.6], vertical_alignment="center")
    head_l.markdown('<div class="rd-head">' + ui.title_html(f"Rundown for {day:%a, %d %b %Y}")
                    + ui.counts_html(counts, uncategorised, MODE) + "</div>", unsafe_allow_html=True)
    if head_r.button("Save Draft", type="primary", key="save_draft", icon=":material/save:", width="stretch"):
        if items:
            save_draft()
            st.rerun()
        # shown just below the header by the message loop that follows
        ss.messages.append(("error", "Nothing to save yet. Add headlines on Fetch and Add, then save the draft."))

closed = closed_reason(day, CFG)
if closed:
    why = "a weekend" if closed == "weekend" else f"an NSE holiday ({closed})"
    st.info(f"{day:%a, %d %b %Y} is {why}. No rundown is sent on this day.")

for kind, msg in ss.messages:
    getattr(st, kind)(msg)
ss.messages = []

# Tab bar kept in session state. st.tabs forgets the open tab whenever anything above it changes
# (a message, a warning), which threw users back to tab 1; only the open tab is drawn.
TABS = ["Fetch and Add", "Review", "Order", "Export"]
if "nav_next" in ss:                       # set by an action that should open another tab
    ss.nav = ss.pop("nav_next")
if ss.get("nav") not in TABS:              # first run, or a name from an older version
    ss.nav = TABS[0]


def _open_tab(name):
    ss.nav = name


# Four full-width buttons drawn as underlined tabs (core/ui.py); the open tab is the primary one.
# Buttons rather than st.tabs, which forgot the open tab when a message appeared above it. If the
# styling ever fails to apply they still work, they just look like plain buttons.
with st.container(key="main_nav"):
    for col, name in zip(st.columns(len(TABS), gap="small"), TABS):
        col.button(name, key=f"tab_{TABS.index(name)}", on_click=_open_tab, args=(name,),
                   type="primary" if ss.nav == name else "secondary", width="stretch")
active = ss.nav


def empty_state(text, sheet=False):
    """Dashed box with the message. The tab bar above is the way to other tabs."""
    st.markdown(ui.empty_html(text, sheet=sheet), unsafe_allow_html=True)

if "candidates" not in ss:                 # loaded here so Export can use it without opening tab 1
    text = STORE.read_text(f"{DATA}/candidates/{day.isoformat()}.json")[0]
    ss.candidates = json.loads(text) if text else None

# ---------------------------------------------------------------- 1. fetch and add
if active == TABS[0]:
    d_start, d_end = default_window(day, CFG)
    wk = f"win_{day.isoformat()}"
    if f"{wk}_sd" not in ss:
        ss[f"{wk}_sd"], ss[f"{wk}_st"] = d_start.date(), d_start.time()
        ss[f"{wk}_ed"], ss[f"{wk}_et"] = d_end.date(), d_end.time()
    start = datetime.combine(ss[f"{wk}_sd"], ss[f"{wk}_st"], TZ)
    end = datetime.combine(ss[f"{wk}_ed"], ss[f"{wk}_et"], TZ)
    hours = (end - start).total_seconds() / 3600
    is_default = (start, end) == (d_start, d_end)

    cand = ss.candidates
    has_cand = bool(cand and "sources_report" in cand)
    span_txt = (f"{hours:g} hour" + ("" if hours == 1 else "s")) if hours > 0 else "Invalid"

    with st.container(key="card_fetch"):
        s_l, s_w, s_c, s_f = st.columns([6.2, 1.5, 1.5, 1.6], vertical_alignment="center")
        if has_cand:
            age, is_old = fetch_age(cand.get("fetched_at", ""), datetime.now(TZ))
            bold = (f"Fetched by {cand.get('fetched_by', '–')} at {cand.get('fetched_at', '')[11:16]} IST"
                    + (f" ({age})" if age else ""))
            rest = f"for {fmt_dt(cand['window_start'])} → {fmt_dt(cand['window_end'])}."
            if is_old:
                rest += " This list may be out of date. Select Fetch Headlines for newer ones."
            s_l.markdown(ui.status_html(bold, rest, "stale" if is_old else "fresh", MODE), unsafe_allow_html=True)
        else:
            s_l.markdown(ui.status_html("", f"Nothing fetched yet. Window {fmt_dt(start.isoformat())} → "
                                            f"{fmt_dt(end.isoformat())} · {span_txt}.", "none", MODE), unsafe_allow_html=True)
        with s_w.popover(f"Window: {'Default' if is_default else 'Custom'}"):
            st.markdown("### News Window")
            w1, w2 = st.columns(2)
            w1.date_input("From Date", key=f"{wk}_sd", format="DD/MM/YYYY")
            w2.time_input("From Time", key=f"{wk}_st", step=timedelta(minutes=15))
            w3, w4 = st.columns(2)
            w3.date_input("To Date", key=f"{wk}_ed", format="DD/MM/YYYY")
            w4.time_input("To Time", key=f"{wk}_et", step=timedelta(minutes=15))
            st.caption(f"Span: {span_txt}.")
            if st.button("Reset to Default", disabled=is_default, key="reset_window"):   # key must not start with win_
                for k in ("sd", "st", "ed", "et"):
                    ss.pop(f"{wk}_{k}", None)
                st.rerun()
        if has_cand and s_c.button("Clear Fetched List", key="clear_fetch_ask"):
            ss.confirm_clear = True
        if s_f.button("Fetch Headlines", type="primary", disabled=hours <= 0):
            with st.spinner(f"Reading {len(CFG['fetch']['sources'])} sources…"):
                result = fetch_candidates(
                    CFG, start, end, recent(), MATCHER,
                    assess=lambda cands: apply_noise(cands, CFG, RELEVANCE, len(REF["not_picked"])))
                temp = [Item(source_url=c["url"], headline=c["title"], fno_symbol=c["fno_symbol"])
                        for c in result["candidates"]]
                for e in classify(temp, CFG, HISTORY, fno_loaded=bool(FNO_SYMBOLS)):
                    ss.messages.append(("error", e))
                for c, it in zip(result["candidates"], temp):
                    c.update(section=it.section, tier=it.tier, confidence=round(it.confidence, 2), flags=it.flags)
                result.update(date=day.isoformat(), fetched_by=user,
                              fetched_at=datetime.now(TZ).isoformat(timespec="minutes"))
                try:
                    append_style_write(f"{DATA}/candidates/{day.isoformat()}.json",
                                       lambda _t: json.dumps(result, ensure_ascii=False, indent=1),
                                       f"Candidates {day} by {user}")
                except StoreError as exc:
                    ss.messages.append(("warning", f"Fetched, but the list could not be saved for colleagues: {exc}"))
                ss.candidates, ss.picked = result, set()
                bump()
            st.rerun()

        if has_cand:
            c = cand["counts"]
            left_out = c["outside_window"] + c["sent_recently"] + c["duplicate_link"] + c["video_or_live"]
            st.markdown(ui.stat_strip_html([
                ("Sources Read", f"{c['sources'] - c['sources_failed']} of {c['sources']}", ""),
                ("Headlines Found", f"{c['read']:,}", ""),
                ("In Window", f"{c['in_window']:,}", ""),
                ("To Review", f"{c['stories']:,}", "Stories left after noise is hidden and identical stories are grouped."),
                ("Hidden as Noise", f"{c.get('hidden', 0):,}", "Shown with Show Hidden Headlines below."),
                ("Grouped Together", f"{c['grouped_away']:,}", "Reworded versions of a story already shown."),
            ]), unsafe_allow_html=True)
            if ss.get("confirm_clear"):
                st.warning("This removes the saved list for this date for everyone. Headlines already added to Review stay. "
                           "Skipped headlines from this list will not be recorded for training when you finalise.")
                y, n, _sp = st.columns([2, 2, 5])
                if y.button("Yes, Clear It", type="primary", key="clear_fetch_yes"):
                    try:
                        append_style_write(f"{DATA}/candidates/{day.isoformat()}.json", lambda _t: "{}",
                                           f"Candidates cleared {day} by {user}")
                        ss.candidates, ss.picked = None, set()
                        ss.messages.append(("success", "Fetched list cleared. Select Fetch Headlines to start again."))
                        ss.pop("confirm_clear", None)
                        bump()
                    except StoreError as exc:
                        st.error(f"Could not clear the saved list: {exc}")
                    else:
                        st.rerun()
                if n.button("Cancel", key="clear_fetch_no"):
                    ss.pop("confirm_clear", None)
                    st.rerun()
            if cand["errors"]:
                st.warning(f"{len(cand['errors'])} source route(s) could not be read. Other sources are unaffected. "
                           "Details under Source Details.")
            with st.expander("Source Details"):
                st.caption(f"Left out before review: {c['outside_window']:,} outside the window, {c['sent_recently']} sent in the "
                           f"last {CFG['app']['recent_days_for_repeat_check']} days, {c['duplicate_link']} duplicate "
                           f"links, {c['video_or_live']} video or live pages ({left_out:,} in all). "
                           f"{c['no_time']} without a publish time are kept for you to judge.")
                st.dataframe(pd.DataFrame(cand["sources_report"]).rename(columns={
                    "source": "Source", "group": "Group", "route": "Route", "read": "Headlines Found"}),
                    hide_index=True)
                for e in cand["errors"]:
                    st.caption(f"{e['source']} ({e['route']}): {e['reason']}.")

    if has_cand:
        left_col, right_col = st.columns([8, 4], gap="medium")
        with left_col, st.container(key="card_cands"):
            have = {it.source_url for it in items}
            everything = [x for x in cand["candidates"] if x["url"] not in have]
            hidden_pool = [x for x in everything if x.get("hidden")]
            pool = [x for x in everything if not x.get("hidden")]

            hdr_l, hdr_r = st.columns([5, 3], vertical_alignment="center")
            show_hidden = hdr_r.toggle(f"Show Hidden Headlines ({len(hidden_pool)})", key=f"show_hidden_{ss.ver}")
            base = hidden_pool if show_hidden else pool
            sec_counts = {s: sum(1 for x in base if x.get("section") == s) for s in SECTIONS}
            sec_counts["Uncategorised"] = sum(1 for x in base if x.get("section") == UNCATEGORIZED)
            options = ["All"] + SECTIONS + ["Uncategorised"]
            hdr_l.markdown(f"### {'Hidden Headlines' if show_hidden else 'Candidates'} ({len(base)})")
            choice = st.segmented_control(
                "Show", options, default="All", key=f"cand_filter_{ss.ver}", label_visibility="collapsed",
                format_func=lambda o: f"All {len(base)}" if o == "All" else f"{o} {sec_counts[o]}")
            choice = choice or "All"
            view_key = f"{choice}_{'hidden' if show_hidden else 'shown'}"
            if ss.get("cand_choice") != view_key:
                # Ticks live in ss.picked; drop the tables' own edit memory so they redraw from it.
                for k in [k for k in ss if str(k).startswith(f"cand_{ss.ver}_")]:
                    del ss[k]
                ss.cand_choice = view_key
            view = base if choice == "All" else [
                x for x in base if x.get("section") == (UNCATEGORIZED if choice == "Uncategorised" else choice)]

            if show_hidden and hidden_pool:
                by_reason = {}
                for x in hidden_pool:
                    by_reason[x["hidden"]] = by_reason.get(x["hidden"], 0) + 1
                st.caption("Hidden because: " + " · ".join(
                    f"{REASON_LABELS.get(r, r)} {n}" for r, n in sorted(by_reason.items(), key=lambda kv: -kv[1]))
                    + ". Tick any you want; they are added like the others.")

            def note(x):
                parts = []
                if x.get("paywalled"):
                    parts.append("Paywalled")
                if "low_confidence" in x.get("flags", []):
                    parts.append("Check section")
                return ", ".join(parts)

            def published(x):
                p = x.get("published_ist")
                return datetime.fromisoformat(p).strftime("%d %b %H:%M") if p else "–"

            before = set(ss.picked)
            if not view:
                st.caption("No headlines to show. Everything here is already in today's list, or the filter hides it.")
            else:
                rows = []
                for x in view:
                    r = {"add": x["url"] in ss.picked, "section": x.get("section", UNCATEGORIZED), "headline": x["title"],
                         "source": x["source"] + (f" +{len(x['versions'])}" if x.get("versions") else ""),
                         "published": published(x),
                         "relevance": None if x.get("relevance") is None else round(100 * x["relevance"]),
                         "fno": x.get("fno_symbol", ""), "note": note(x), "url": x["url"]}
                    if show_hidden:
                        r["reason"] = REASON_LABELS.get(x["hidden"], x["hidden"])
                    rows.append(r)
                df = pd.DataFrame(rows)
                cfg_cols = {
                    "add": st.column_config.CheckboxColumn("Add", width="small"),
                    "section": st.column_config.TextColumn("Section", width="small"),
                    "headline": st.column_config.TextColumn("Headline", width="large"),
                    "source": st.column_config.TextColumn("Source", width="medium",
                                                          help="+N: other sources carrying the same story. See them in the Story Inspector."),
                    "published": st.column_config.TextColumn("Published (IST)", width="small"),
                    "relevance": st.column_config.ProgressColumn(
                        "Relevance", min_value=0, max_value=100, format="%d%%", width="small",
                        help="How closely the headline matches what made past rundowns. Improves as days are finalised."),
                    "fno": st.column_config.TextColumn("F&O", width="small"),
                    "note": st.column_config.TextColumn("Note", width="small"),
                    "url": st.column_config.LinkColumn("Link", display_text="Open", width="small"),
                    "reason": st.column_config.TextColumn("Hidden Because", width="medium"),
                }
                edited = st.data_editor(
                    df, key=f"cand_{ss.ver}_{view_key}", hide_index=True, height=520,
                    disabled=[col for col in df.columns if col != "add"], column_config=cfg_cols)
                for row in edited.itertuples():
                    (ss.picked.add if row.add else ss.picked.discard)(row.url)

            versions = [dict(v, lead=x["title"]) for x in pool for v in x.get("versions", [])]
            if versions and not show_hidden:
                with st.expander(f"All Versions of Grouped Stories ({len(versions)})"):
                    st.caption("Tick a version here to use that source's link instead of, or as well as, the lead row.")
                    vdf = pd.DataFrame([{"add": v["url"] in ss.picked, "headline": v["title"], "source": v["source"],
                                         "published": published(v), "lead": v["lead"], "url": v["url"]}
                                        for v in versions])
                    vedit = st.data_editor(
                        vdf, key=f"vers_{ss.ver}", hide_index=True,
                        disabled=[col for col in vdf.columns if col != "add"],
                        column_config={
                            "add": st.column_config.CheckboxColumn("Add", width="small"),
                            "headline": st.column_config.TextColumn("Headline", width="large"),
                            "source": st.column_config.TextColumn("Source"),
                            "published": st.column_config.TextColumn("Published (IST)", width="small"),
                            "lead": st.column_config.TextColumn("Grouped Under", width="large"),
                            "url": st.column_config.LinkColumn("Link", display_text="Open", width="small"),
                        })
                    for row in vedit.itertuples():
                        (ss.picked.add if row.add else ss.picked.discard)(row.url)

            newly = ss.picked - before
            if newly:                       # the row just ticked is the one shown in the Story Inspector
                ss.inspect = sorted(newly)[0]

            all_versions = [v for x in everything for v in x.get("versions", [])]
            titles = {x["url"]: x["title"] for x in everything} | {v["url"]: v["title"] for v in all_versions}
            chosen = [u for u in ss.picked if u in titles]
            f_l, f_m, f_r = st.columns([4, 1.6, 1.8], vertical_alignment="center")
            f_l.caption(f"{len(chosen)} selected across all filters.")
            if f_m.button("Clear Selection", disabled=not chosen):
                ss.picked = set()
                bump()
                st.rerun()
            if f_r.button(f"Add {len(chosen)} Selected", type="primary", disabled=not chosen):
                add_entries([{"url": u, "headline": titles[u], "origin": "candidate"} for u in chosen])
                ss.picked = set()
                st.rerun()
        with right_col, st.container(key="card_inspect"):
            st.markdown("### Story Inspector")
            lead_of = {x["url"]: x for x in everything}
            lead_of |= {v["url"]: x for x in everything for v in x.get("versions", [])}
            x = lead_of.get(ss.get("inspect"))
            if x:
                st.markdown(ui.inspector_html(x, tier_label(CFG, x.get("tier") or "other"),
                                              REASON_LABELS.get(x.get("hidden"), x.get("hidden") or ""),
                                              published, MODE), unsafe_allow_html=True)
            else:
                st.caption("Tick a headline to see its grouped versions, suggested tier and source here.")

    with st.expander("Add Links by Hand"):
        pasted = st.text_area("Links", height=150, placeholder="One link per line: Telegram picks, TabCopy output or any other links")
        _, a_r = st.columns([5, 1.3])
        if a_r.button("Add Links", disabled=not pasted.strip()):
            add_entries([{"url": u, "origin": "pasted"} for u in parse_urls(pasted)])
            st.rerun()

# ---------------------------------------------------------------- 2. review
if active == TABS[1]:
    if not items:
        empty_state("Add headlines on the Fetch and Add tab first.")
    else:
        # Duplicates first, so flags and counts below are current. A pair stops counting once one side
        # is excluded, or once Keep Both is chosen for it.
        kept_pairs = ss.setdefault("dup_kept", set())
        dups = [(a, b, r) for a, b, r in refresh_duplicate_flags(items, CFG)
                if a.include and b.include and frozenset((a.id, b.id)) not in kept_pairs]
        dup_ids = {it.id for a, b, _ in dups for it in (a, b)}
        for it in items:
            if "possible_duplicate" in it.flags and it.id not in dup_ids:
                it.drop_flag("possible_duplicate")

        def needs_action(it):
            return not it.headline or "action_required" in it.flags

        filters = {
            "Needs Attention": lambda it: (needs_action(it) or it.section == UNCATEGORIZED
                                           or "possible_duplicate" in it.flags or "low_confidence" in it.flags),
            "All": lambda it: True,
            "Action Required": needs_action,
            "Duplicates": lambda it: "possible_duplicate" in it.flags,
            "Low Confidence": lambda it: "low_confidence" in it.flags,
        }
        f_counts = {k: sum(1 for it in items if f(it)) for k, f in filters.items()}
        if "review_filter" not in ss:
            ss.review_filter = "Needs Attention" if f_counts["Needs Attention"] else "All"

        def _keep_filter():
            if not ss.get("review_filter"):
                ss.review_filter = "All"

        with st.container(key="card_review"):
            rf_l, rf_r = st.columns([7, 3], vertical_alignment="center")
            rf_l.segmented_control("Show", list(filters), key="review_filter", on_change=_keep_filter,
                                   format_func=lambda k: f"{k} {f_counts[k]}", label_visibility="collapsed")
            rf_r.caption("Pinned to top: resolve flagged items before ordering.")
            filt = ss.get("review_filter") or "All"

            if dups and filt in ("Needs Attention", "Duplicates", "All"):
                st.markdown(f"### Possible Duplicates ({len(dups)})")
                st.caption("Keep Left or Keep Right unticks Include on the other headline. Nothing is deleted.")
                for a, b, r in dups:
                    d_l, d1, d2, d3 = st.columns([6, 1.3, 1.3, 1.3], vertical_alignment="center")
                    d_l.markdown(ui.dup_html(r, a.headline, ui.domain(a.source_url), b.headline, ui.domain(b.source_url)),
                                 unsafe_allow_html=True)
                    pair = f"{a.id}_{b.id}"
                    if d1.button("Keep Left", key=f"dupL_{pair}"):
                        b.include = False
                        bump()
                        st.rerun()
                    if d2.button("Keep Right", key=f"dupR_{pair}"):
                        a.include = False
                        bump()
                        st.rerun()
                    if d3.button("Keep Both", key=f"dupB_{pair}"):
                        kept_pairs.add(frozenset((a.id, b.id)))
                        bump()
                        st.rerun()

            def rank(it):     # flagged rows pinned to the top, original order otherwise
                if needs_action(it):
                    return 0
                if "possible_duplicate" in it.flags:
                    return 1
                if it.section == UNCATEGORIZED or "low_confidence" in it.flags:
                    return 2
                return 3

            view = sorted((it for it in items if filters[filt](it)), key=rank)
            if not view:
                st.caption("Nothing needs attention. Select All to see every headline." if filt == "Needs Attention"
                           else "No headlines match this filter.")
            else:
                df = pd.DataFrame([{
                    "id": it.id, "include": it.include, **{s: it.section == s for s in SECTIONS},
                    "headline": it.headline, "tier": it.tier, "F&O": it.fno_symbol, "flags": ", ".join(it.flags),
                    "conf": round(100 * it.confidence), "short_url": it.short_url, "source_url": it.source_url,
                } for it in view]).set_index("id")
                edited = st.data_editor(
                    # Full height, no inner scroll: after each change the page keeps its scroll position.
                    df, key=f"review_{ss.ver}_{filt}", height=40 + 35 * len(df),
                    disabled=["flags", "conf", "short_url", "source_url"],
                    column_config={
                        "include": st.column_config.CheckboxColumn("Include", width="small"),
                        **{s: st.column_config.CheckboxColumn(s, width="small", help=f"Tick to move this headline to {s}.")
                           for s in SECTIONS},
                        "tier": st.column_config.SelectboxColumn("Tier", options=ALL_TIERS, required=True),
                        "headline": st.column_config.TextColumn("Headline", width="large"),
                        "F&O": st.column_config.TextColumn("F&O", width="small"),
                        "flags": st.column_config.TextColumn("Flags"),
                        "conf": st.column_config.ProgressColumn("Confidence", min_value=0, max_value=100, format="%d%%"),
                        "short_url": st.column_config.LinkColumn("Short Link"),
                        "source_url": st.column_config.LinkColumn("Source Link"),
                    })
                by_id = {it.id: it for it in items}
                changed = False
                for iid, row in edited.iterrows():
                    it, orig = by_id[iid], df.loc[iid]
                    if bool(row["include"]) != bool(orig["include"]):
                        it.include, changed = bool(row["include"]), True
                    # Section boxes act like radio buttons: the box you tick wins; unticking alone is undone.
                    ticked = [s for s in SECTIONS if bool(row[s])]
                    was = [s for s in SECTIONS if bool(orig[s])]
                    if ticked != was:
                        new_sec = next((s for s in ticked if s not in was), None)
                        changed = True                       # redraw either way, so one box shows ticked
                        if new_sec:
                            it.section, it.position = new_sec, 10**6   # goes to the end of its tier group
                            if it.tier not in tiers_for(CFG, it.section):
                                it.tier = "other"
                    if row["tier"] != orig["tier"]:
                        it.tier, changed = (row["tier"] if row["tier"] in tiers_for(CFG, it.section) else "other"), True
                    head = (row["headline"] or "").strip()
                    if head != (orig["headline"] or ""):
                        it.headline, changed = head, True
                        if head:
                            it.drop_flag("action_required")
                            if MATCHER and not it.fno_symbol:
                                it.fno_symbol = MATCHER.match(head)
                    new_fno = (row["F&O"] or "").strip().upper()
                    if new_fno != (orig["F&O"] or ""):
                        it.fno_symbol, changed = new_fno, True
                if changed:
                    bump()      # keeps the Order tab and this table in step
                    st.rerun()

            r_l, r_m, r_r = st.columns([5, 1.6, 1.4], vertical_alignment="center")
            r_l.caption("A headline moved to another section goes to the end of its tier group there.")
            todo = [it for it in items if it.headline and it.section == UNCATEGORIZED]
            if r_m.button(f"Categorise {len(todo)} Remaining", disabled=not todo):
                run_classify(todo)
                reset_order()
                bump()
                st.rerun()
            if r_r.button("Re-categorise All", help="Overwrites the sections and tiers you changed."):
                run_classify([it for it in items if it.headline])
                reset_order()
                bump()
                st.rerun()

# ---------------------------------------------------------------- 3. order
if active == TABS[2]:
    if not items:
        empty_state("Add headlines on the Fetch and Add tab first.")
    else:
        grouped = normalize_sections(items, CFG)
        shown = SECTIONS + ([UNCATEGORIZED] if grouped.get(UNCATEGORIZED) else [])
        o_l, _, o_r = st.columns([5, 2, 1.8], vertical_alignment="center")
        sec = o_l.segmented_control("Section", shown, default=SECTIONS[0], key=f"order_sec_{len(shown)}",
                                    label_visibility="collapsed",
                                    format_func=lambda s: f"{'Uncategorised' if s == UNCATEGORIZED else s} {len(grouped.get(s, []))}")
        sec = sec or SECTIONS[0]
        if o_r.button("Reset to Standard Order"):
            reset_order()
            ss.order_sel = None
            bump()
            st.rerun()

        sec_items = grouped.get(sec, [])
        by_id = {it.id: it for it in items}
        left, right = st.columns([7, 5], gap="medium")
        with left:
            tier_keys = tiers_for(CFG, sec)
            key = f"order_{sec}_{ss.ver}"
            try:
                val = order_list(
                    rows=[{"id": it.id, "text": it.headline or it.source_url, "fno": it.fno_symbol, "tier": it.tier}
                          for it in sec_items],
                    tiers=[{"key": t, "label": tier_label(CFG, t)} for t in tier_keys],
                    selected=ss.order_sel, max_height=40 + 27 * len(sec_items) + 24 * len(tier_keys), key=key)
            except Exception as exc:   # never lose the rundown over the drag list: fall back to numbers
                val = None
                st.warning("The drag-and-drop list could not load, so positions are shown as numbers instead. "
                           f"Technical detail: {exc.__class__.__name__}: {exc}")
                fb = pd.DataFrame([{"id": it.id, "position": n, "tier": it.tier, "headline": it.headline}
                                   for n, it in enumerate(sec_items, 1)]).set_index("id")
                fb_edit = st.data_editor(
                    fb, key=f"order_fb_{sec}_{ss.ver}", disabled=["headline"],
                    column_config={
                        "position": st.column_config.NumberColumn("Position", min_value=1, step=1, width="small"),
                        "tier": st.column_config.SelectboxColumn("Tier", options=tier_keys or ["other"], required=True),
                        "headline": st.column_config.TextColumn("Headline", width="large")})
                if not fb_edit.equals(fb):
                    # Lower number first; on a tie the headline you just moved goes first.
                    moved = {i for i in fb.index if fb_edit.loc[i, "position"] != fb.loc[i, "position"]}
                    order = sorted(fb_edit.index, key=lambda i: (fb_edit.loc[i, "position"], i not in moved))
                    for pos, iid in enumerate(order, 1):
                        by_id[iid].position, by_id[iid].tier = pos, fb_edit.loc[iid, "tier"]
                    bump()
                    st.rerun()
            # Each change carries a unique id; apply it once, and only if it lists exactly this section's
            # headlines (a stale value from before the list reloaded is ignored instead of misapplied).
            if (val and val.get("nonce") and val["nonce"] != ss.order_nonce.get(key)
                    and sorted(val.get("order", [])) == sorted(it.id for it in sec_items)):
                ss.order_nonce[key] = val["nonce"]
                for pos, iid in enumerate(val["order"], 1):
                    if iid in by_id:
                        by_id[iid].position = pos
                        by_id[iid].tier = val["tiers"].get(iid, by_id[iid].tier)
                ss.order_sel = val.get("selected")
                st.rerun()

        with right:
            sel = by_id.get(ss.order_sel)
            with st.container(key="card_selected"):
                st.markdown("### Selected Headline")
                if not sel or sel not in sec_items:
                    st.caption("Click a headline in the list to move it to a position, another section or another tier.")
                else:
                    pos = sec_items.index(sel) + 1
                    st.caption(f"Position {pos} of {len(sec_items)} · {sec} · {tier_label(CFG, sel.tier)}")
                    st.write(sel.headline)
                    p_l, p_r = st.columns([3, 2], vertical_alignment="bottom")
                    new_pos = p_l.number_input("Move to Position", min_value=1, max_value=len(sec_items), value=pos,
                                               step=1, key=f"pos_{sel.id}_{ss.ver}")
                    if p_r.button("Move", key="mv_pos", disabled=new_pos == pos):
                        move_to_position(sec_items, sel, int(new_pos))
                        bump()
                        st.rerun()
                    s_l, s_r = st.columns([3, 2], vertical_alignment="bottom")
                    targets = [s for s in SECTIONS if s != sec]
                    new_sec = s_l.selectbox("Move to Section", targets, key=f"sec_{sel.id}_{ss.ver}")
                    if s_r.button("Move", key="mv_sec"):
                        sel.section, sel.position = new_sec, 10**6
                        if sel.tier not in tiers_for(CFG, new_sec):
                            sel.tier = "other"
                        ss.order_sel = None
                        ss.messages.append(("info", f"Moved to {new_sec}, at the end of its tier group."))
                        bump()
                        st.rerun()
                    if sec in SECTIONS:
                        tier_opts = tiers_for(CFG, sec)
                        new_tier = st.selectbox("Tier", tier_opts,
                                                index=tier_opts.index(sel.tier) if sel.tier in tier_opts else len(tier_opts) - 1,
                                                format_func=lambda t: tier_label(CFG, t), key=f"tier_{sel.id}_{ss.ver}")
                        if new_tier != sel.tier:
                            sel.tier, sel.position = new_tier, 10**6      # end of the new group
                            bump()
                            st.rerun()
            if sec in SECTIONS and sec_items:
                with st.container(key="note_preview"):
                    st.markdown(f"### Preview · {sec}")
                    with st.container(height=300, border=False):
                        st.code(render_clean({sec: sec_items}, day, CFG, quarter, title=False), language=None, wrap_lines=True)

# ---------------------------------------------------------------- 4. export
if active == TABS[3]:
    if not items:
        empty_state("No note yet. Add and categorise headlines first.", sheet=True)
    else:
        errors = validate(items, CFG)
        grouped = normalize_sections(items, CFG)
        grouped = {s: v for s, v in grouped.items() if s in SECTIONS}
        clean = "" if errors else render_clean(grouped, day, CFG, quarter)
        ref = "" if errors else render_reference(grouped, day, CFG, user, quarter)
        if errors:
            st.error("Fix these before exporting:")
            for e in errors:
                st.write("• " + e)
        else:
            st.markdown(ui.check_html("All checks passed."), unsafe_allow_html=True)
        n_l, n_r = st.columns([56, 44], gap="large")
        with n_l:
            if errors:
                st.markdown(ui.empty_html("The note appears here once the checks pass.", sheet=True), unsafe_allow_html=True)
            else:
                st.markdown(ui.note_sheet_html(clean), unsafe_allow_html=True)
                with st.expander("Plain Text to Copy"), st.container(key="note_export"):
                    st.code(clean, language=None)   # exact export text, with the copy button
        with n_r, st.container(key="card_export"):
            st.markdown("### Section Summary")
            st.markdown(ui.summary_html({s: len(grouped.get(s, [])) for s in SECTIONS}, MODE), unsafe_allow_html=True)
            st.markdown(ui.caption_rule_html("Copy this into the Apps Script as before. Nothing is sent from this app."),
                        unsafe_allow_html=True)
            st.download_button("Download Clean Text", clean, f"Rundown_{day:%Y-%m-%d}.txt", disabled=bool(errors),
                               icon=":material/download:")
            st.download_button("Download Reference Text", ref, f"Rundown_reference_{day:%Y-%m-%d}.txt",
                               disabled=bool(errors), icon=":material/download:")
            finalise = st.button("Finalise and Save", type="primary", disabled=bool(errors),
                                 help="Saves this rundown to past rundowns, the review log and the draft file.")
            fin_msg = st.empty()          # the finalise result is shown here, inside the card
        if finalise and not errors:
            now = datetime.now(TZ)
            headings = {s: section_heading(s, day, CFG, quarter) for s in SECTIONS}
            new_rows = records.history_rows(grouped, day, headings, user)
            try:
                append_style_write(
                    f"{DATA}/history.csv",
                    lambda t: records.write_csv(records.replace_day(records.read_csv(t), day, new_rows),
                                                records.HISTORY_COLS),
                    f"History {day} by {user}")
                append_style_write(
                    f"{DATA}/review_log.csv",
                    lambda t: records.write_csv(records.read_csv(t) + records.review_rows(items, day, user, now),
                                                records.REVIEW_COLS),
                    f"Review log {day} by {user}")
                if ss.get("candidates") and "candidates" in ss.candidates:
                    used = {it.source_url for it in items}
                    skipped = []
                    for x in ss.candidates["candidates"]:
                        group_urls = {x["url"]} | {v["url"] for v in x.get("versions", [])}
                        if not x.get("hidden") and not (group_urls & used):
                            skipped.append({"date": day.isoformat(), "headline": x["title"], "source": x["source"]})
                    if skipped:
                        append_style_write(
                            NOT_PICKED_PATH,
                            lambda t: records.write_csv([r for r in records.read_csv(t) if r.get("date") != day.isoformat()]
                                                        + skipped, NOT_PICKED_COLS),
                            f"Not picked {day} by {user}")
                body = records.dump_draft(items, day, user, now, quarter, finalised=True)
                write(dpath, body, f"Finalised {day} by {user}", force=True)
                note_update("history.csv", user, None)
                ss.draft_meta = records.load_draft(body)
                ss.ref_key += 1
                fin_msg.markdown(ui.check_html(f"Saved {len(new_rows)} headlines to past rundowns and the review log."),
                                 unsafe_allow_html=True)
            except (StoreError, ConflictError) as exc:
                fin_msg.error(f"Saving failed, nothing partial is hidden from you: {exc}")
