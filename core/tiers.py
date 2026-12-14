"""Tier (order block) from keyword lists in rundown_config.toml [tier_keywords].

The tier with the most keyword hits wins; ties go to the tier listed first.
No hits -> "other". Terms written in capitals (SEBI, IT, HAL) match only in
capitals; other terms ignore case.
"""
import re
from functools import lru_cache

from .config import tiers_for


@lru_cache(maxsize=4096)
def _pattern(term: str) -> re.Pattern:
    flags = 0 if term.isupper() else re.IGNORECASE
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", flags)


def assign_tier(headline: str, section: str, cfg) -> str:
    table = cfg.get("tier_keywords", {}).get(section, {})
    best, best_hits = "other", 0
    for tier in tiers_for(cfg, section):
        hits = sum(1 for term in table.get(tier, []) if _pattern(term).search(headline or ""))
        if hits > best_hits:
            best, best_hits = tier, hits
    return best
