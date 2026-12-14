"""Section + tier assignment: Gemini proposes, fixed rules override.

Failure is explicit: if Gemini errors, items keep UNCATEGORIZED and get an
"llm_error" flag. Nothing silently defaults to ECO.
"""
import re

from .config import all_sections, tiers_for
from .gemini import GeminiError, generate_json
from .models import UNCATEGORIZED, Item


def _word_regex(terms) -> re.Pattern:
    alts = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])", re.IGNORECASE)


def is_results_story(headline: str, cfg) -> bool:
    return bool(_word_regex(cfg["rules"]["results_terms"]).search(headline or ""))


def rule_section(item: Item, cfg) -> tuple[str, str] | None:
    """Return (section, tier) when a fixed rule applies, else None."""
    if item.fno_symbol and is_results_story(item.headline, cfg):
        return "QUA", ""                       # tier (sector) still comes from the model
    if _word_regex(cfg["rules"]["ind_regulator_terms"]).search(item.headline or ""):
        return "IND", "regulators_markets"
    return None


def select_examples(history_rows: list[dict], per_section: int, sections: list[str]) -> list[tuple[str, str]]:
    """Most recent sent headlines per section, as few-shot examples."""
    rows = sorted(history_rows, key=lambda r: r.get("date", ""), reverse=True)
    out, counts = [], {s: 0 for s in sections}
    for r in rows:
        sec = r.get("section", "")
        head = (r.get("clean_headline") or r.get("headline") or "").strip()
        if sec in counts and head and counts[sec] < per_section:
            out.append((head, sec))
            counts[sec] += 1
    return out


def build_prompt(items: list[Item], cfg, examples) -> str:
    secs = all_sections(cfg)
    lines = [
        "You sort Indian-market news headlines into sections of a morning rundown "
        "for an institutional equities desk. Classify each headline; do not rewrite it.",
        "",
        "Sections:",
    ]
    for s in secs:
        lines.append(f"- {s}: {cfg['sections']['descriptions'][s]} Tiers: {', '.join(tiers_for(cfg, s))}.")
    lines += [
        f"- {UNCATEGORIZED}: use only if you genuinely cannot tell.",
        "",
        "Pick the tier from the chosen section's list. For QUA the tier is the company's sector.",
        "confidence is 0 to 1.",
        "",
        "Examples from past rundowns (headline => section):",
    ]
    lines += [f"{h} => {s}" for h, s in examples]
    lines += ["", "Headlines to classify (id: headline):"]
    lines += [f"{it.id}: {it.headline}" for it in items]
    return "\n".join(lines)


def response_schema(cfg) -> dict:
    return {
        "type": "ARRAY",
        "items": {
            "type": "OBJECT",
            "properties": {
                "id": {"type": "STRING"},
                "section": {"type": "STRING", "enum": all_sections(cfg) + [UNCATEGORIZED]},
                "tier": {"type": "STRING"},
                "confidence": {"type": "NUMBER"},
            },
            "required": ["id", "section", "tier", "confidence"],
        },
    }


def _apply_rules(item: Item, cfg) -> None:
    rule = rule_section(item, cfg)
    if rule:
        sec, tier = rule
        if sec != item.section and item.section != UNCATEGORIZED:
            item.add_flag("rule_override")
        item.section = sec
        if tier:
            item.tier = tier
    if item.section == "QUA" and not item.fno_symbol:
        # Standing rule: QUA is F&O names only. You can still move it back by hand.
        item.section = "IND"
        item.add_flag("results_not_fno")
    if item.tier not in tiers_for(cfg, item.section):
        item.tier = "other"


def classify(items: list[Item], cfg, api_key: str, model: str, examples, session=None) -> list[str]:
    """Classify items in place. Returns a list of error messages (empty on success)."""
    errors = []
    by_id = {it.id: it for it in items}
    size = int(cfg["gemini"]["batch_size"])
    for start in range(0, len(items), size):
        batch = items[start:start + size]
        try:
            result = generate_json(build_prompt(batch, cfg, examples), response_schema(cfg),
                                   api_key, model, session=session,
                                   timeout=int(cfg["gemini"]["timeout_seconds"]))
        except GeminiError as exc:
            errors.append(str(exc))
            for it in batch:
                it.add_flag("llm_error")
            continue
        seen = set()
        for row in result if isinstance(result, list) else []:
            it = by_id.get(str(row.get("id")))
            if not it:
                continue
            seen.add(it.id)
            it.section = row.get("section", UNCATEGORIZED)
            it.tier = row.get("tier", "other")
            try:
                it.confidence = float(row.get("confidence", 0))
            except (TypeError, ValueError):
                it.confidence = 0.0
            it.drop_flag("llm_error")
        for it in batch:
            if it.id not in seen:
                it.add_flag("llm_missing")
    for it in items:
        _apply_rules(it, cfg)
        if it.section == UNCATEGORIZED:
            it.tier = "other"
        it.suggested_section, it.suggested_tier = it.section, it.tier
    return errors
