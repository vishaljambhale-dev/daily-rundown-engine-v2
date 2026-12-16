"""Noise filters and relevance score for fetched candidates.

Two layers, both hide (never delete): every hidden headline keeps a reason and
stays one click away in the app.
1. Rules from rundown_config.toml [noise]: page types (URL paths) and headline
   patterns that never make the rundown: investment calls, technical charts,
   domestic index moves, live blogs and price tickers, off-topic news, and
   pages that are not articles.
2. A relevance score: naive Bayes trained on what made past rundowns
   (history.csv) against candidates that were shown but not picked
   (not_picked.csv, written when a day is finalised) plus a small seed list.
   It only hides once it has learned from enough skipped headlines.
"""
import math
import re
from collections import Counter
from urllib.parse import urlparse

from .learned import tokens

# Reasons shown in the app, in the order rules are checked.
REASON_LABELS = {
    "page_type": "Not a news article (slideshow, live blog, video, quote page)",
    "section": "Outside the business, markets and economy sections",
    "investment_call": "Investment call or analyst view",
    "technical": "Technical or chart-based stock list",
    "index_move": "Domestic index move or market update",
    "live_or_price": "Live update or price ticker",
    "off_topic": "Off-topic (crime, sports, entertainment, social media)",
    "too_short": "Too short to be a headline",
    "low_relevance": "Low relevance score",
}


def _compile(patterns):
    return [re.compile(p, re.I) for p in patterns]


class NoiseRules:
    def __init__(self, cfg):
        n = cfg.get("noise", {})
        self.paths = [p.lower() for p in n.get("url_paths", [])]
        self.sections = {host.lower(): [p.lower() for p in paths]
                         for host, paths in n.get("allowed_sections", {}).items()}
        self.title = {reason: _compile(n.get("titles", {}).get(reason, []))
                      for reason in ("investment_call", "technical", "index_move", "live_or_price", "off_topic")}
        self.keep = _compile(n.get("always_keep", []))
        self.min_words = int(n.get("min_words", 5))

    def reason(self, title: str, url: str) -> str:
        """First matching reason, or '' if the headline passes."""
        u = urlparse(url or "")
        host, path = u.netloc.lower().removeprefix("www."), u.path.lower()
        if any(p in path for p in self.paths):
            return "page_type"
        allowed = self.sections.get(host)
        if allowed and not any(path.startswith(p) for p in allowed):
            return "section"
        for reason in ("investment_call", "technical", "index_move"):      # always excluded
            if any(p.search(title) for p in self.title[reason]):
                return reason
        if any(p.search(title) for p in self.keep):
            return ""
        for reason in ("live_or_price", "off_topic"):
            if any(p.search(title) for p in self.title[reason]):
                return reason
        if len(re.findall(r"\w+", title)) < self.min_words:
            return "too_short"
        return ""


class RelevanceModel:
    """P(makes the rundown) from words and word pairs.

    Each class's word rates are smoothed towards the combined rate (strength
    `alpha` words), so a word the small 'not picked' set has never seen counts
    as neutral instead of as evidence; words neither set has seen are ignored.
    Class priors are equal, and the log-odds are averaged per word so long
    headlines are not pushed to the extremes."""

    def __init__(self, picked: list[str], not_picked: list[str], alpha: float = 200.0):
        self.counts = {True: Counter(), False: Counter()}
        for label, docs in ((True, picked), (False, not_picked)):
            for d in docs:
                self.counts[label].update(set(tokens(d)))
        self.n = {True: len(picked), False: len(not_picked)}
        self.all = self.counts[True] + self.counts[False]
        self.all_total = sum(self.all.values()) or 1
        self.totals = {k: sum(c.values()) for k, c in self.counts.items()}
        self.alpha = alpha

    @property
    def trained(self) -> bool:
        return self.n[True] > 0 and self.n[False] > 0

    def _rate(self, label, t):
        bg = self.all[t] / self.all_total
        return (self.counts[label][t] + self.alpha * bg) / (self.totals[label] + self.alpha)

    def score(self, headline: str) -> float:
        if not self.trained:
            return 0.5
        toks = [t for t in set(tokens(headline)) if self.all[t]]
        if not toks:
            return 0.5
        llr = sum(math.log(self._rate(True, t) / self._rate(False, t)) for t in toks) / len(toks)
        d = max(-30.0, min(30.0, -4.0 * llr))
        return 1.0 / (1.0 + math.exp(d))


def apply_noise(candidates: list[dict], cfg, model: RelevanceModel | None, negatives_seen: int) -> dict:
    """Set `relevance` and `hidden` (reason key or '') on each candidate and its
    versions. Returns counts per reason."""
    rules = NoiseRules(cfg)
    n = cfg.get("noise", {})
    threshold = float(n.get("relevance_threshold", 0.25))
    use_model = model is not None and model.trained and negatives_seen >= int(n.get("min_not_picked", 150))
    counts = Counter()
    for c in candidates:
        c["relevance"] = round(model.score(c["title"]), 2) if model is not None and model.trained else None
        reason = rules.reason(c["title"], c["url"])
        if not reason and use_model and c["relevance"] < threshold:
            reason = "low_relevance"
        c["hidden"] = reason
        if reason:
            counts[reason] += 1
    return dict(counts)
