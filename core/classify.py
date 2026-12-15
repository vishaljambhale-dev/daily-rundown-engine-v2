"""Section + tier assignment: the trained model proposes, fixed rules override.

Failure is explicit: with no history to learn from, items stay UNCATEGORIZED
with a "no_model" flag. Nothing silently defaults to ECO.
"""
import re

from .config import all_sections
from .learned import SectionModel
from .models import UNCATEGORIZED, Item
from .tiers import assign_tier


def _word_regex(terms) -> re.Pattern:
    alts = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])", re.IGNORECASE)


def is_results_story(headline: str, cfg) -> bool:
    return bool(_word_regex(cfg["rules"]["results_terms"]).search(headline or ""))


def rule_section(item: Item, cfg) -> tuple[str, str] | None:
    """Return (section, tier or "") when a fixed rule applies, else None."""
    if item.fno_symbol and is_results_story(item.headline, cfg):
        return "QUA", ""
    if _word_regex(cfg["rules"]["ind_regulator_terms"]).search(item.headline or ""):
        return "IND", "regulators_markets"
    return None


def classify(items: list[Item], cfg, history_rows: list[dict], fno_loaded: bool = True) -> list[str]:
    """Classify items in place. Returns messages to show (empty when all went well)."""
    model = SectionModel(history_rows, all_sections(cfg))
    low = float(cfg["classifier"]["low_confidence"])
    errors = []
    if not model.trained:
        errors.append("No past rundowns to learn from yet. Upload past rundowns under Reference data in the sidebar; "
                      "headlines are left UNCATEGORIZED until then.")
    for it in items:
        for f in ("no_model", "low_confidence", "rule_override", "results_not_fno", "fno_unverified"):
            it.drop_flag(f)
        if not it.headline:
            continue
        if model.trained:
            it.section, it.confidence = model.predict(it.headline)
            if it.confidence < low:
                it.add_flag("low_confidence")
        else:
            it.section, it.confidence = UNCATEGORIZED, 0.0
            it.add_flag("no_model")

        rule_tier = ""
        rule = rule_section(it, cfg)
        if rule:
            if rule[0] != it.section and it.section != UNCATEGORIZED:
                it.add_flag("rule_override")
            it.section, rule_tier = rule
        if it.section == "QUA" and not it.fno_symbol:
            if fno_loaded:              # standing rule: QUA is F&O names only; move back by hand if needed
                it.section = "IND"
                it.add_flag("results_not_fno")
            else:
                it.add_flag("fno_unverified")
        it.tier = "other" if it.section == UNCATEGORIZED else (rule_tier or assign_tier(it.headline, it.section, cfg))
        it.suggested_section, it.suggested_tier = it.section, it.tier
    return errors
