"""Daily Rundown Engine – Streamlit front end.

Flow: 1 Add articles -> 2 Review -> 3 Order -> 4 Export. Admin holds reference data.
All logic lives in core/; this file only wires it to the UI.
Nothing here sends email or messages: the export is copied into the Apps Script by hand.
"""
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from streamlit_sortables import sort_items

from core import records
from core.classify import classify, select_examples
from core.config import all_sections, load_config, tiers_for
from core.fno import FnoMatcher, parse_aliases_csv, parse_fno_csv
from core.models import UNCATEGORIZED, Item
from core.ordering import apply_positions, grouped_by_position, standard_order
from core.pipeline import build_items, parse_urls, refresh_duplicate_flags
from core.quarter import quarter_label
from core.render import render_clean, render_reference, section_heading
from core.store import ConflictError, GitHubStore, LocalStore, StoreError
from core.validate import validate

st.set_page_config(page_title="Daily Rundown Engine", layout="wide")
CFG = load_config()
TZ = ZoneInfo(CFG["app"]["timezone"])
DATA = CFG["storage"]["data_dir"]
SECTIONS = all_sections(CFG)
ALL_TIERS = sorted({t for s in SECTIONS for t in tiers_for(CFG, s)})
LABEL_ID = re.compile(r"·([0-9a-f]{8})$")


def secret(name, default=""):
    try:
        return st.secrets.get(name, default) or default
    except Exception:  # no secrets file at all (local run)
        return default


@st.cache_resource(show_spinner=False)
def get_store():
    token = secret("GITHUB_TOKEN")
    if not token:
        store = LocalStore(".local_data")
        store.ensure_branch()
        return store, False
    store = GitHubStore(secret("GITHUB_REPO"), secret("DATA_BRANCH", CFG["storage"]["data_branch"]), token)
    store.ensure_branch()
    return store, True


try:
    STORE, ON_GITHUB = get_store()
except StoreError as exc:
    st.error(f"Cannot reach the GitHub data branch: {exc}")
    st.stop()

MODEL = secret("GEMINI_MODEL", CFG["gemini"]["model"])
API_KEY = secret("GEMINI_API_KEY")

# ---------------------------------------------------------------- state
ss = st.session_state
ss.setdefault("items", [])          # list[Item]
ss.setdefault("shas", {})           # path -> last-seen sha
ss.setdefault("ver", 0)             # bump to reset editors after outside changes
ss.setdefault("messages", [])
ss.setdefault("conflict", None)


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


@st.cache_data(ttl=600, show_spinner=False)
def reference_data(refresh_key: int):
    history = records.read_csv(STORE.read_text(f"{DATA}/history.csv")[0])
    fno_text = STORE.read_text(f"{DATA}/fno_symbols.csv")[0]
    alias_text = STORE.read_text(f"{DATA}/company_aliases.csv")[0] or ""
    symbols = parse_fno_csv(fno_text) if fno_text else {}
    return history, symbols, parse_aliases_csv(alias_text), alias_text


ss.setdefault("ref_key", 0)
HISTORY, FNO_SYMBOLS, ALIASES, ALIAS_TEXT = reference_data(ss.ref_key)
MATCHER = FnoMatcher(FNO_SYMBOLS, ALIASES) if FNO_SYMBOLS else None

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("Daily Rundown")
    user = st.selectbox("Prepared by", CFG["app"]["users"], key="user")
    day = st.date_input("Rundown date", value=datetime.now(TZ).date(), format="DD/MM/YYYY")
    if ss.get("day") != day:
        ss.day, ss.items, ss.messages, ss.conflict = day, [], [], None
        ss.pop("draft_meta", None)
        ss.pop("quarter_loaded", None)
        bump()
    default_q = ss.get("quarter_loaded") or quarter_label(day, CFG["quarter"]["year_style"])
    quarter = st.text_input("Results quarter", value=default_q,
                            help="Used in the heading 'QUARTERLY RESULTS - <quarter>'. Change it if needed.")

    st.divider()
    dpath = records.draft_path(DATA, day)
    if "draft_meta" not in ss:
        text = read(dpath)
        ss.draft_meta = records.load_draft(text) if text else None
    meta = ss.draft_meta
    if meta:
        state = "finalised" if meta.get("finalised") else "draft"
        st.caption(f"Saved {state}: {meta['saved_by']}, {meta['saved_at'][11:16]} IST, {len(meta['items'])} items")
        if st.button("Load saved version"):
            ss.items = [Item.from_dict(it.to_dict()) for it in meta["items"]]
            if meta.get("quarter_label"):
                ss.quarter_loaded = meta["quarter_label"]
            bump()
            st.rerun()
    else:
        st.caption("Nothing saved for this date yet.")
    if st.button("Check for a newer save", help="See whether a colleague has saved this date since you opened it."):
        ss.pop("draft_meta", None)
        st.rerun()

    if st.button("Save draft to GitHub", type="primary", disabled=not ss.items):
        body = records.dump_draft(ss.items, day, user, datetime.now(TZ), quarter)
        try:
            write(dpath, body, f"Draft {day} by {user}")
            ss.draft_meta = records.load_draft(body)
            st.success("Draft saved.")
        except ConflictError:
            ss.conflict = body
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

    st.divider()
    if not ON_GITHUB:
        st.warning("Local mode: GITHUB_TOKEN not set, nothing is saved to GitHub.")
    if not FNO_SYMBOLS:
        st.warning("F&O list missing (Admin tab). QUA cannot be assigned without it.")
    if not API_KEY:
        st.warning("GEMINI_API_KEY missing: categorising is off.")

items: list[Item] = ss.items


# ---------------------------------------------------------------- helpers
def run_classify(targets: list[Item]):
    if not targets:
        return
    examples = select_examples(HISTORY, int(CFG["gemini"]["few_shot_per_section"]), SECTIONS)
    with st.spinner(f"Categorising {len(targets)} headlines with {MODEL}…"):
        errors = classify(targets, CFG, API_KEY, MODEL, examples)
    for e in errors:
        ss.messages.append(("error", f"Categorising failed – items left UNCATEGORIZED. {e}"))


def reset_order():
    apply_positions(standard_order(items, CFG), suggested=True)


def add_entries(entries):
    bar = st.progress(0.0, text="Fetching headlines and shortening links…")
    new, notes = build_items(entries, items, CFG, MATCHER, records.recent_urls(
        HISTORY, day, int(CFG["app"]["recent_days_for_repeat_check"])),
        progress=lambda n, t: bar.progress(n / t, text=f"{n}/{t}"))
    bar.empty()
    items.extend(new)
    for n in notes:
        ss.messages.append(("warning", n))
    run_classify([it for it in new if it.headline])
    refresh_duplicate_flags(items, CFG)
    reset_order()
    ss.messages.append(("info", f"Added {len(new)} of {len(entries)} links; order reset to the standard order."))
    bump()


def label(it: Item) -> str:
    tag = f"[{it.fno_symbol}] " if it.fno_symbol else ""
    return f"{tag}{it.headline or it.source_url}  ·{it.id}"


# ---------------------------------------------------------------- tabs
for kind, msg in ss.messages:
    getattr(st, kind)(msg)
ss.messages = []

t_add, t_review, t_order, t_export, t_admin = st.tabs(
    ["1 · Add articles", "2 · Review", "3 · Order", "4 · Export", "Admin"])

with t_add:
    st.subheader("Paste article links")
    pasted = st.text_area("One link per line (Telegram picks, TabCopy output, anything)", height=180)
    if st.button("Fetch headlines", type="primary", disabled=not pasted.strip()):
        add_entries([{"url": u, "origin": "pasted"} for u in parse_urls(pasted)])
        st.rerun()

    st.subheader("Collected candidates")
    cand_text = STORE.read_text(f"{DATA}/candidates/{day.isoformat()}.json")[0]
    if not cand_text:
        st.caption("No candidates file for this date (the collector runs at 05:47 IST on weekdays).")
    else:
        cand = json.loads(cand_text)
        c = cand["counts"]
        st.caption(f"Generated {cand['generated_at'][11:16]} IST · fetched {c['fetched']} · "
                   f"kept {c['kept']} · already sent {c['sent_recently']} · older than window {c['old']}")
        for e in cand.get("feed_errors", []):
            st.warning(f"Feed error: {e}")
        have = {it.source_url for it in items}
        df = pd.DataFrame([{"add": False, "score": x["score"], "title": x["title"], "source": x["source"],
                            "F&O": x.get("fno_symbol", ""), "similar_to": x.get("similar_to", ""),
                            "via": x["via"], "url": x["url"]}
                           for x in cand["candidates"] if x["url"] not in have])
        if df.empty:
            st.caption("All candidates are already in today's list.")
        else:
            picked = st.data_editor(df, key=f"cand_{ss.ver}", hide_index=True,
                                    disabled=[c for c in df.columns if c != "add"],
                                    column_config={"url": st.column_config.LinkColumn("url")})
            chosen = picked[picked["add"]]
            if st.button(f"Add {len(chosen)} selected", disabled=chosen.empty):
                add_entries([{"url": r.url, "headline": r.title, "origin": "candidate"}
                             for r in chosen.itertuples()])
                st.rerun()

with t_review:
    if not items:
        st.info("Add articles first.")
    else:
        counts = {s: sum(1 for it in items if it.include and it.section == s) for s in SECTIONS + [UNCATEGORIZED]}
        cols = st.columns(len(counts))
        for col, (s, n) in zip(cols, counts.items()):
            col.metric(s, n)
        df = pd.DataFrame([{
            "id": it.id, "include": it.include, "section": it.section, "tier": it.tier,
            "headline": it.headline, "F&O": it.fno_symbol, "flags": ", ".join(it.flags),
            "conf": round(it.confidence, 2), "short_url": it.short_url, "source_url": it.source_url,
        } for it in items]).set_index("id")
        edited = st.data_editor(
            df, key=f"review_{ss.ver}", height=560,
            disabled=["flags", "conf", "short_url", "source_url"],
            column_config={
                "section": st.column_config.SelectboxColumn(options=SECTIONS + [UNCATEGORIZED], required=True),
                "tier": st.column_config.SelectboxColumn(options=ALL_TIERS, required=True),
                "headline": st.column_config.TextColumn(width="large"),
                "short_url": st.column_config.LinkColumn(), "source_url": st.column_config.LinkColumn(),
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

        c1, c2 = st.columns(2)
        todo = [it for it in items if it.headline and (it.section == UNCATEGORIZED or "llm_error" in it.flags)]
        if c1.button(f"Categorise {len(todo)} uncategorised", disabled=not todo or not API_KEY):
            run_classify(todo)
            reset_order()
            bump()
            st.rerun()
        if c2.button("Re-categorise everything (overwrites your edits)", disabled=not API_KEY):
            run_classify([it for it in items if it.headline])
            reset_order()
            bump()
            st.rerun()
        dups = refresh_duplicate_flags(items, CFG)
        if dups:
            with st.expander(f"{len(dups)} possible duplicate pair(s)"):
                for a, b, r in dups:
                    st.write(f"{r:.0%} · {a.headline}  ↔  {b.headline}")

with t_order:
    if not items:
        st.info("Add articles first.")
    else:
        if st.button("Reset to standard order"):
            reset_order()
            bump()
            st.rerun()
        grouped = grouped_by_position(items, CFG)
        shown = [s for s in SECTIONS + [UNCATEGORIZED] if s in SECTIONS or grouped.get(s)]
        containers = [{"header": section_heading(s, day, CFG, quarter) if s in SECTIONS else UNCATEGORIZED,
                       "items": [label(it) for it in grouped.get(s, [])]} for s in shown]
        st.caption("Drag to reorder, or drag between sections to move a headline.")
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

with t_export:
    if not items:
        st.info("Add articles first.")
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
            c1, c2, c3 = st.columns(3)
            c1.download_button("Clean Rundown .txt", clean, f"Rundown_{day:%Y-%m-%d}.txt")
            c2.download_button("Full Reference .txt", ref, f"Rundown_reference_{day:%Y-%m-%d}.txt")
            if c3.button("Finalise and save to GitHub", type="primary"):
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
                    ss.draft_meta = records.load_draft(body)
                    ss.ref_key += 1
                    st.success(f"Saved {len(new_rows)} headlines to history and the review log.")
                except (StoreError, ConflictError) as exc:
                    st.error(f"Saving failed, nothing partial is hidden from you: {exc}")

with t_admin:
    st.write(f"Storage: {'GitHub ' + secret('GITHUB_REPO') + ' @ ' + secret('DATA_BRANCH', CFG['storage']['data_branch']) if ON_GITHUB else 'local folder'}")
    st.write(f"Model: `{MODEL}` · history rows: {len(HISTORY)} · F&O symbols: {len(FNO_SYMBOLS)} · aliases: {len(ALIASES)}")
    if st.button("Reload reference data"):
        ss.ref_key += 1
        st.rerun()

    st.subheader("F&O list")
    up = st.file_uploader("NSE permitted lot size file (CSV) or a symbol,name CSV", type="csv", key="fno_up")
    if up is not None:
        try:
            syms = parse_fno_csv(up.getvalue().decode("utf-8-sig"))
            st.write(f"{len(syms)} symbols found, e.g. {', '.join(list(syms)[:8])}")
            if st.button("Save F&O list"):
                body = records.write_csv([{"symbol": k, "name": v} for k, v in sorted(syms.items())], ["symbol", "name"])
                append_style_write(f"{DATA}/fno_symbols.csv", lambda _t: body, f"F&O list update by {user}")
                ss.ref_key += 1
                st.success("Saved.")
        except ValueError as exc:
            st.error(str(exc))

    st.subheader("Company aliases")
    st.caption("Short names used in headlines, one per line: alias,symbol (e.g. M&M Fin,M&MFIN).")
    starter = (Path(__file__).parent / "seed" / "company_aliases.csv").read_text(encoding="utf-8")
    if not ALIAS_TEXT:
        st.caption("No aliases saved yet – the starter list below is not active until you save it.")
    alias_body = st.text_area("aliases", value=ALIAS_TEXT or starter, height=200, label_visibility="collapsed")
    if st.button("Save aliases"):
        append_style_write(f"{DATA}/company_aliases.csv", lambda _t: alias_body, f"Aliases update by {user}")
        ss.ref_key += 1
        st.success("Saved.")

    st.subheader("Import past rundowns")
    hist_up = st.file_uploader("Labelled history CSV (e.g. Daily_Rundown_labelled_Jul-Dec_2026.csv)",
                               type="csv", key="hist_up")
    if hist_up is not None:
        rows = records.read_csv(hist_up.getvalue().decode("utf-8-sig"))
        days = sorted({r["date"] for r in rows})
        st.write(f"{len(rows)} rows across {len(days)} days.")
        if st.button("Merge into history (replaces those dates)"):
            def merge(text):
                hist = records.read_csv(text)
                keep = [r for r in hist if r.get("date") not in set(days)]
                return records.write_csv(keep + rows, records.HISTORY_COLS)
            append_style_write(f"{DATA}/history.csv", merge, f"History import by {user}")
            ss.ref_key += 1
            st.success("Merged.")
