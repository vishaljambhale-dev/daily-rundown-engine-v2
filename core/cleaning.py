"""Headline and URL clean-up, duplicate detection (flag only)."""
import re
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING_PREFIXES = ("utm_",)
_TRACKING_KEYS = {"ref", "fbclid", "gclid", "mc_cid", "mc_eid", "cmpid"}


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def suffix_pattern(suffixes) -> re.Pattern:
    alts = "|".join(re.escape(s) for s in sorted(suffixes, key=len, reverse=True))
    return re.compile(rf"\s*[-|–—:]\s*(?:{alts})\s*$", re.IGNORECASE)


def cfg_suffix_pattern(cfg) -> re.Pattern:
    """Publisher names and category tags from [cleaning], as one pattern."""
    c = cfg["cleaning"]
    return suffix_pattern(list(c["publisher_suffixes"]) + list(c.get("category_suffixes", [])))


def strip_suffix(headline: str, pattern: re.Pattern) -> str:
    cleaned = normalize_ws(headline)
    while True:
        new = pattern.sub("", cleaned).strip()
        if new == cleaned:
            return cleaned
        cleaned = new


def has_suffix(headline: str, pattern: re.Pattern) -> bool:
    return bool(pattern.search(headline or ""))


def canonical_url(url: str) -> str:
    """Drop tracking parameters and fragments so the same article compares equal."""
    url = (url or "").strip()
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith(_TRACKING_PREFIXES) and k.lower() not in _TRACKING_KEYS]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))


def similarity(a: str, b: str) -> float:
    ta = re.sub(r"[^a-z0-9 ]", " ", (a or "").lower()).split()
    tb = re.sub(r"[^a-z0-9 ]", " ", (b or "").lower()).split()
    if not ta or not tb:
        return 0.0
    return SequenceMatcher(None, ta, tb).ratio()


def near_duplicates(headlines: list[str], threshold: float) -> list[tuple[int, int, float]]:
    """Pairs of indexes whose headlines look like the same story."""
    pairs = []
    for i in range(len(headlines)):
        for j in range(i + 1, len(headlines)):
            r = similarity(headlines[i], headlines[j])
            if r >= threshold:
                pairs.append((i, j, round(r, 2)))
    return pairs
