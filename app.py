"""Daily Rundown Engine – Streamlit front end.

Flow: 1 Fetch and add -> 2 Review -> 3 Order -> 4 Export. Reference data lives
in the sidebar and in the repo's data branch, so it is loaded every session.
All logic lives in core/; this file only wires it to the UI.
Nothing here sends email or messages: the export is copied into the Apps Script by hand.

UI conventions: sentence case for every label; one primary button per card
(its main action), every other button secondary; section codes stay in capitals.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from streamlit_sortables import sort_items

from core import records
from core.classify import classify
from core.config import all_sections, load_config, tiers_for
from core.fno import FnoMatcher, parse_aliases_csv, parse_fno_csv
from core.models import UNCATEGORIZED, Item
from core.ordering import apply_positions, grouped_by_position, standard_order
from core.pipeline import build_items, parse_urls, refresh_duplicate_flags
from core.quarter import quarter_label
from core.render import render_clean, render_reference, section_heading
from core.sources import fetch_candidates
from core.store import ConflictError, GitHubStore, LocalStore, StoreError
from core.validate import validate
from core.window import closed_reason, default_window, holiday_years

st.set_page_config(page_title="Daily Rundown Engine", layout="wide")
CFG = load_config()
TZ = ZoneInfo(CFG["app"]["timezone"])
DATA = CFG["storage"]["data_dir"]
SECTIONS = all_sections(CFG)
ALL_TIERS = sorted({t for s in SECTIONS for t in tiers_for(CFG, s)})
LABEL_ID = re.compile(r"·([0-9a-f]{8})$")
META_PATH = f"{DATA}/reference_meta.json"

# Layout only: colours come from .streamlit/config.toml so light and dark both work.
st.markdown("""<style>
.stTabs [data-baseweb="tab-list"] {display: grid; grid-template-columns: repeat(4, 1fr); gap: 0;}
.stTabs [data-baseweb="tab"] {justify-content: center; height: 3.25rem;}
.stTabs [data-baseweb="tab"] p {font-size: 1.05rem; font-weight: 600;}
.stButton button, .stDownloadButton button {font-weight: 600;}
section[data-testid="stSidebar"] .stButton button,
section[data-testid="stSidebar"] .stDownloadButton button {width: 100%;}
h1 {font-size: 1.75rem !important;} h2 {font-size: 1.4rem !important;} h3 {font-size: 1.1rem !important;}
</style>""", unsafe_allow_html=True)


def secret(name, default=""):
    try:
        return st.secrets.get(name, default) or default
    except Exception:  # no secrets file at all (local run)
        return default


@st.cache_resource(show_spinner=False)
def get_store(token, repo, branch):
    # Arguments are the cache key: changing a secret builds a fresh store
    # instead of reusing a Local-mode store cached before the secret was added.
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
ss.setdefault("rundown_items", [])  # list[Item]; not "items" – that name is a SessionState method
ss.setdefault("shas", {})           # path -> last-seen sha
ss.setdefault("ver", 0)             # bump to reset editors after outside changes
ss.setdefault("messages", [])
ss.setdefault("conflict", None)
ss.setdefault("ref_key", 0)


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
    """Record who updated a reference file, when, and how many rows it holds."""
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
    return {
        "history": records.read_csv(history_text or None), "history_text": history_text,
        "fno": parse_fno_csv(fno_text) if fno_text else {}, "fno_text": fno_text,
        "aliases": parse_aliases_csv(alias_text), "alias_text": alias_text,
        "meta": json.loads(meta_text) if meta_text else {},
    }


REF = reference_data(ss.ref_key)
HISTORY, FNO_SYMBOLS, ALIASES = REF["history"], REF["fno"], REF["aliases"]
MATCHER = FnoMatcher(FNO_SYMBOLS, ALIASES) if FNO_SYMBOLS else None


def updated_caption(name):
    m = REF["meta"].get(name)
    return f"Updated {m['updated_at'][:10]} {m['updated_at'][11:16]} by {m['updated_by']}" if m else "Update date not recorded"


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Daily Rundown Engine")

    st.subheader("Rundown")
    user = st.selectbox("Prepared by", CFG["app"]["users"], key="user")
    day = st.date_input("Rundown date", value=datetime.now(TZ).date(), format="DD/MM/YYYY")
    if ss.get("day") != day:
        ss.day, ss["rundown_items"], ss.messages, ss.conflict = day, [], [], None
        for k in ("draft_meta", "quarter_loaded", "candidates"):
            ss.pop(k, None)
        bump()
    default_q = ss.get("quarter_loaded") or quarter_label(day, CFG["quarter"]["year_style"])
    quarter = st.text_input("Results quarter", value=default_q,
                            help="Used in the heading 'QUARTERLY RESULTS - <quarter>'.")

    st.subheader("Draft")
    dpath = records.draft_path(DATA, day)
    if "draft_meta" not in ss:
        text = read(dpath)
        ss.draft_meta = records.load_draft(text) if text else None
    meta = ss.draft_meta
    if meta:
        state = "Finalised" if meta.get("finalised") else "Draft"
        st.caption(f"{state} saved by {meta['saved_by']} at {meta['saved_at'][11:16]} IST · {len(meta['items'])} headlines")
        if st.button("Load saved version"):
            ss["rundown_items"] = [Item.from_dict(it.to_dict()) for it in meta["items"]]
            if meta.get("quarter_label"):
                ss.quarter_loaded = meta["quarter_label"]
            bump()
            st.rerun()
    else:
        st.caption("Nothing saved for this date yet.")
    if st.button("Check for a newer save", help="See whether a colleague has saved this date since you opened it."):
        ss.pop("draft_meta", None)
        st.rerun()
    if ss.conflict:
        st.warning("Someone else saved this date after you loaded it.")
        c1, c2 = st.columns(2)
        if c1.button("Load theirs"):
            ss.pop("draft_meta", None)
            ss.conflict = None
            st.rerun()
        if c2.button("Overwrite"):
            write(dpath, ss.conflict, f"Draft {day} by {user} (overwrite)", force=True)
            ss.draft_meta, ss.conflict = records.load_draft(ss.conflict), None
            st.success("Overwritten.")

    st.subheader("Reference data")
    st.caption("Stored in the repo's data branch and loaded automatically. Replace a file only when it changes.")

    with st.expander(f"F&O list · {len(FNO_SYMBOLS)} symbols"):
        st.caption(updated_caption("fno_symbols.csv"))
        if REF["fno_text"]:
            st.download_button("Download", REF["fno_text"], "fno_symbols.csv", key="dl_fno")
        up = st.file_uploader("Replace with NSE's lot size file (CSV)", type="csv", key="fno_up")
        if up is not None:
            try:
                syms = parse_fno_csv(up.getvalue().decode("utf-8-sig"))
                st.caption(f"{len(syms)} symbols found, e.g. {', '.join(list(syms)[:6])}")
                if st.button("Save F&O list"):
                    body = records.write_csv([{"symbol": k, "name": v} for k, v in sorted(syms.items())],
                                             ["symbol", "name"])
                    append_style_write(f"{DATA}/fno_symbols.csv", lambda _t: body, f"F&O list update by {user}")
                    note_update("fno_symbols.csv", user, len(syms))
                    ss.ref_key += 1
                    st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    days_in_history = len({r["date"] for r in HISTORY})
    with st.expander(f"Past rundowns · {len(HISTORY):,} headlines"):
        st.caption(f"{days_in_history} days. Updated automatically each time a rundown is finalised. "
                   + updated_caption("history.csv"))
        if REF["history_text"]:
            st.download_button("Download", REF["history_text"], "history.csv", key="dl_hist")
        hist_up = st.file_uploader("Merge a labelled CSV (replaces the dates it contains)", type="csv", key="hist_up")
        if hist_up is not None:
            rows = records.read_csv(hist_up.getvalue().decode("utf-8-sig"))
            new_days = {r["date"] for r in rows}
            st.caption(f"{len(rows)} rows across {len(new_days)} days.")
            if st.button("Merge into past rundowns"):
                def merge(text):
                    keep = [r for r in records.read_csv(text) if r.get("date") not in new_days]
                    return records.write_csv(keep + rows, records.HISTORY_COLS)
                append_style_write(f"{DATA}/history.csv", merge, f"History import by {user}")
                note_update("history.csv", user, None)
                ss.ref_key += 1
                st.rerun()

    with st.expander(f"Company aliases · {len(ALIASES)} entries"):
        st.caption("Short names used in headlines, one per line: alias,symbol (e.g. M&M Fin,M&MFIN).")
        starter = (Path(__file__).parent / "seed" / "company_aliases.csv").read_text(encoding="utf-8")
        if not REF["alias_text"]:
            st.caption("No aliases saved yet. The starter list is not active until you save it.")
        alias_body = st.text_area("Aliases", value=REF["alias_text"] or starter, height=180,
                                  label_visibility="collapsed")
        if st.button("Save aliases"):
            append_style_write(f"{DATA}/company_aliases.csv", lambda _t: alias_body, f"Aliases update by {user}")
            note_update("company_aliases.csv", user, None)
            ss.ref_key += 1
            st.rerun()

    if st.button("Reload reference data"):
        ss.ref_key += 1
        st.rerun()

    st.subheader("Holidays")
    years = holiday_years(CFG)
    st.caption(f"NSE holidays loaded for {', '.join(map(str, sorted(years))) or 'no year'}. "
               f"Source: {CFG['holidays']['source']}.")
    if day.year not in years:
        st.warning(f"No NSE holidays for {day.year} in the config. Add them from NSE's circular, "
                   "or the default window may span a holiday.")

    st.divider()
    if ON_GITHUB:
        st.caption(f"Connected to GitHub · {secret('GITHUB_REPO')} · {secret('DATA_BRANCH', 'data')} branch")
    else:
        st.warning("Local mode: GITHUB_TOKEN not set, nothing is saved to GitHub.")
    if not FNO_SYMBOLS:
        st.warning("F&O list missing. QUA cannot be assigned without it.")
    if not HISTORY:
        st.warning("No past rundowns loaded, so headlines cannot be categorised yet.")
    st.caption("Light or dark mode: app menu (⋮, top right) > Settings > Theme.")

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
    bump()


def label(it: Item) -> str:
    tag = f"[{it.fno_symbol}] " if it.fno_symbol else ""
    return f"{tag}{it.headline or it.source_url}  ·{it.id}"


def save_draft():
    body = records.dump_draft(items, day, user, datetime.now(TZ), quarter)
    try:
        write(dpath, body, f"Draft {day} by {user}")
        ss.draft_meta = records.load_draft(body)
        ss.messages.append(("success", "Draft saved."))
    except ConflictError:
        ss.conflict = body


# ---------------------------------------------------------------- header
head_l, head_r = st.columns([3, 2], vertical_alignment="bottom")
head_l.title(f"Rundown for {day:%a, %d %b %Y}")
with head_r:
    counts = {s: sum(1 for it in items if it.include and it.section == s) for s in SECTIONS}
    uncategorised = sum(1 for it in items if it.include and it.section == UNCATEGORIZED)
    c_text, c_btn = st.columns([3, 1], vertical_alignment="center")
    c_text.caption(" · ".join(f"{s} **{n}**" for s, n in counts.items()) + f" · Uncategorised **{uncategorised}**")
    if c_btn.button("Save draft", disabled=not items):
        save_draft()
        st.rerun()

closed = closed_reason(day, CFG)
if closed:
    why = "a weekend" if closed == "weekend" else f"an NSE holiday ({closed})"
    st.warning(f"{day:%a, %d %b %Y} is {why}. No rundown is sent on this day.")

for kind, msg in ss.messages:
    getattr(st, kind)(msg)
ss.messages = []

t_add, t_review, t_order, t_export = st.tabs(["1. Fetch and add", "2. Review", "3. Order", "4. Export"])

# ---------------------------------------------------------------- 1. fetch and add
with t_add:
    d_start, d_end = default_window(day, CFG)
    wk = f"win_{day.isoformat()}"
    if f"{wk}_sd" not in ss:
        ss[f"{wk}_sd"], ss[f"{wk}_st"] = d_start.date(), d_start.time()
        ss[f"{wk}_ed"], ss[f"{wk}_et"] = d_end.date(), d_end.time()

    with st.container(border=True):
        top_l, top_r = st.columns([1, 1])
        top_l.subheader("News window")
        top_r.caption(f"Default: last trading day {CFG['window']['start_time']} to rundown day "
                      f"{CFG['window']['end_time']} IST. Change it if today needs a different span.")
        c1, c2, c3, c4, c5 = st.columns([1.1, 0.8, 1.1, 0.8, 0.8], vertical_alignment="bottom")
        c1.date_input("From date", key=f"{wk}_sd", format="DD/MM/YYYY")
        c2.time_input("From time", key=f"{wk}_st", step=timedelta(minutes=15))
        c3.date_input("To date", key=f"{wk}_ed", format="DD/MM/YYYY")
        c4.time_input("To time", key=f"{wk}_et", step=timedelta(minutes=15))
        start = datetime.combine(ss[f"{wk}_sd"], ss[f"{wk}_st"], TZ)
        end = datetime.combine(ss[f"{wk}_ed"], ss[f"{wk}_et"], TZ)
        hours = (end - start).total_seconds() / 3600
        c5.text_input("Span", value=f"{hours:.0f} hours" if hours > 0 else "Invalid", disabled=True)

        b_l, b_m, b_r = st.columns([4, 1, 1])
        is_default = (start, end) == (d_start, d_end)
        b_l.caption("Using the default window." if is_default else
                    f"Custom window. Default is {d_start:%a %d %b %H:%M} to {d_end:%a %d %b %H:%M}.")
        if b_m.button("Reset to default", disabled=is_default):
            for k in ("sd", "st", "ed", "et"):
                ss.pop(f"{wk}_{k}", None)
            st.rerun()
        if b_r.button("Fetch headlines", type="primary", disabled=hours <= 0):
            with st.spinner(f"Reading {len(CFG['fetch']['sources'])} sources…"):
                result = fetch_candidates(CFG, start, end, recent(), MATCHER)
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
                    ss.messages.append(("warning", f"Fetched, but could not save the list for colleagues: {exc}"))
                ss.candidates = result
            st.rerun()

    if "candidates" not in ss:
        text = STORE.read_text(f"{DATA}/candidates/{day.isoformat()}.json")[0]
        ss.candidates = json.loads(text) if text else None
    cand = ss.candidates

    with st.container(border=True):
        if not cand or "counts" not in cand or "window_end" not in cand:
            st.subheader("Candidates")
            st.caption("Nothing fetched for this date yet. Set the window and select Fetch headlines.")
        else:
            c = cand["counts"]
            st.caption(f"Fetched by {cand.get('fetched_by', '–')} at {cand.get('fetched_at', '')[11:16]} IST for "
                       f"{cand['window_start'][:16].replace('T', ' ')} to {cand['window_end'][:16].replace('T', ' ')} · "
                       f"{c['sources']} sources · {c['read']} read · {c['kept']} in window · "
                       f"{c['outside_window']} outside window · {c['sent_recently']} sent recently · "
                       f"{c['duplicate_link']} duplicate links · {c['no_time']} without a time")
            for e in cand.get("errors", []):
                st.warning(f"Source failed: {e}")

            have = {it.source_url for it in items}
            pool = [x for x in cand["candidates"] if x["url"] not in have]
            hdr_l, hdr_r = st.columns([1, 2], vertical_alignment="center")
            hdr_l.subheader(f"Candidates ({len(pool)})")
            choice = hdr_r.segmented_control("Show", ["All"] + SECTIONS + ["Uncategorised"], default="All",
                                             key=f"cand_filter_{ss.ver}", label_visibility="collapsed")
            if choice and choice != "All":
                want = UNCATEGORIZED if choice == "Uncategorised" else choice
                pool = [x for x in pool if x.get("section") == want]

            if not pool:
                st.caption("No candidates to show. Everything here is already in today's list, or the filter hides it.")
            else:
                def note(x):
                    parts = []
                    if x.get("paywalled"):
                        parts.append("Paywalled")
                    if "low_confidence" in x.get("flags", []):
                        parts.append("Low confidence")
                    if x.get("similar_to"):
                        parts.append(f"Similar to: {x['similar_to'][:60]}")
                    return " · ".join(parts)
                df = pd.DataFrame([{
                    "add": False, "section": x.get("section", UNCATEGORIZED), "headline": x["title"],
                    "source": x["source"], "published": x["published_ist"][11:16] + " " + x["published_ist"][8:10]
                    + "/" + x["published_ist"][5:7] if x["published_ist"] else "", "confidence": round(100 * x.get("confidence", 0.0)),
                    "fno": x.get("fno_symbol", ""), "note": note(x), "url": x["url"]} for x in pool])
                picked = st.data_editor(
                    df, key=f"cand_{ss.ver}_{choice}", hide_index=True, height=480,
                    disabled=[col for col in df.columns if col != "add"],
                    column_config={
                        "add": st.column_config.CheckboxColumn("Add", width="small"),
                        "section": st.column_config.TextColumn("Section", width="small"),
                        "headline": st.column_config.TextColumn("Headline", width="large"),
                        "source": st.column_config.TextColumn("Source"),
                        "published": st.column_config.TextColumn("Published (IST)", width="small"),
                        "confidence": st.column_config.ProgressColumn("Confidence", min_value=0, max_value=100,
                                                                      format="%d%%", width="small"),
                        "fno": st.column_config.TextColumn("F&O", width="small"),
                        "note": st.column_config.TextColumn("Note"),
                        "url": st.column_config.LinkColumn("Link", display_text="Open"),
                    })
                chosen = picked[picked["add"]]
                if st.button(f"Add {len(chosen)} selected", type="primary", disabled=chosen.empty):
                    add_entries([{"url": r.url, "headline": r.headline, "origin": "candidate"}
                                 for r in chosen.itertuples()])
                    st.rerun()

    with st.expander("Add links by hand"):
        pasted = st.text_area("One link per line (Telegram picks, TabCopy output or any other links)", height=150)
        if st.button("Add links", disabled=not pasted.strip()):
            add_entries([{"url": u, "origin": "pasted"} for u in parse_urls(pasted)])
            st.rerun()

# ---------------------------------------------------------------- 2. review
with t_review:
    if not items:
        st.info("Add headlines on the Fetch and add tab first.")
    else:
        df = pd.DataFrame([{
            "id": it.id, "include": it.include, "section": it.section, "tier": it.tier,
            "headline": it.headline, "F&O": it.fno_symbol, "flags": ", ".join(it.flags),
            "conf": round(100 * it.confidence), "short_url": it.short_url, "source_url": it.source_url,
        } for it in items]).set_index("id")
        edited = st.data_editor(
            df, key=f"review_{ss.ver}", height=560,
            disabled=["flags", "conf", "short_url", "source_url"],
            column_config={
                "include": st.column_config.CheckboxColumn("Include", width="small"),
                "section": st.column_config.SelectboxColumn("Section", options=SECTIONS + [UNCATEGORIZED], required=True),
                "tier": st.column_config.SelectboxColumn("Tier", options=ALL_TIERS, required=True),
                "headline": st.column_config.TextColumn("Headline", width="large"),
                "F&O": st.column_config.TextColumn("F&O", width="small"),
                "flags": st.column_config.TextColumn("Flags"),
                "conf": st.column_config.ProgressColumn("Confidence", min_value=0, max_value=100, format="%d%%"),
                "short_url": st.column_config.LinkColumn("Short link"),
                "source_url": st.column_config.LinkColumn("Source link"),
            })
        by_id = {it.id: it for it in items}
        changed = False
        for iid, row in edited.iterrows():
            it, orig = by_id[iid], df.loc[iid]
            if bool(row["include"]) != bool(orig["include"]):
                it.include, changed = bool(row["include"]), True
            if row["section"] != orig["section"]:
                it.section, it.position, changed = row["section"], 10**6, True   # goes to the end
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
        st.caption("A headline moved to another section goes to the end of that section on the Order tab.")

        c1, c2, _ = st.columns([1, 1, 3])
        todo = [it for it in items if it.headline and it.section == UNCATEGORIZED]
        if c1.button(f"Categorise {len(todo)} remaining", disabled=not todo):
            run_classify(todo)
            reset_order()
            bump()
            st.rerun()
        if c2.button("Re-categorise all", help="Overwrites the sections and tiers you changed."):
            run_classify([it for it in items if it.headline])
            reset_order()
            bump()
            st.rerun()
        dups = refresh_duplicate_flags(items, CFG)
        if dups:
            with st.expander(f"Possible duplicates ({len(dups)})"):
                for a, b, r in dups:
                    st.write(f"{r:.0%} · {a.headline}  ↔  {b.headline}")

# ---------------------------------------------------------------- 3. order
with t_order:
    if not items:
        st.info("Add headlines on the Fetch and add tab first.")
    else:
        o_l, o_r = st.columns([5, 1])
        o_l.caption("Drag to reorder, or drag between sections to move a headline.")
        if o_r.button("Reset to standard order"):
            reset_order()
            bump()
            st.rerun()
        grouped = grouped_by_position(items, CFG)
        shown = [s for s in SECTIONS + [UNCATEGORIZED] if s in SECTIONS or grouped.get(s)]
        containers = [{"header": section_heading(s, day, CFG, quarter) if s in SECTIONS else UNCATEGORIZED,
                       "items": [label(it) for it in grouped.get(s, [])]} for s in shown]
        result = sort_items(containers, multi_containers=True, key=f"sorter_{ss.ver}")
        by_id = {it.id: it for it in items}
        moved = False
        for sec, box in zip(shown, result):
            for pos, lab in enumerate(box["items"], 1):
                m = LABEL_ID.search(lab)
                if not m:
                    continue
                it = by_id[m.group(1)]
                if it.section != sec:
                    it.section, moved = sec, True
                    if it.tier not in tiers_for(CFG, sec):
                        it.tier = "other"
                it.position = pos
        if moved:
            bump()
            st.rerun()

# ---------------------------------------------------------------- 4. export
with t_export:
    if not items:
        st.info("Add headlines on the Fetch and add tab first.")
    else:
        errors = validate(items, CFG)
        grouped = grouped_by_position(items, CFG)
        grouped = {s: v for s, v in grouped.items() if s in SECTIONS}
        apply_positions(grouped)        # renumber 1..n in the order shown
        if errors:
            st.error("Fix these before exporting:")
            for e in errors:
                st.write("• " + e)
        else:
            st.success("All checks passed.")
            clean = render_clean(grouped, day, CFG, quarter)
            ref = render_reference(grouped, day, CFG, user, quarter)
            st.caption("Copy this into the Apps Script as before. Nothing is sent from this app.")
            st.code(clean, language=None)
            c1, c2, c3, _ = st.columns([1, 1, 1, 2])
            c1.download_button("Download clean text", clean, f"Rundown_{day:%Y-%m-%d}.txt")
            c2.download_button("Download reference text", ref, f"Rundown_reference_{day:%Y-%m-%d}.txt")
            if c3.button("Finalise and save", type="primary",
                         help="Saves this rundown to past rundowns, the review log and the draft file."):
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
                    body = records.dump_draft(items, day, user, now, quarter, finalised=True)
                    write(dpath, body, f"Finalised {day} by {user}", force=True)
                    note_update("history.csv", user, None)
                    ss.draft_meta = records.load_draft(body)
                    ss.ref_key += 1
                    st.success(f"Saved {len(new_rows)} headlines to past rundowns and the review log.")
                except (StoreError, ConflictError) as exc:
                    st.error(f"Saving failed, nothing partial is hidden from you: {exc}")
