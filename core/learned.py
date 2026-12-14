"""Section classifier trained on your own past rundowns. No external service.

Multinomial naive Bayes over headline words and word pairs. It retrains from
history.csv every time it runs, so every finalised day makes it better.
"""
import math
import re
from collections import Counter

_WORD = re.compile(r"[a-z0-9&%₹$]+")


def tokens(headline: str) -> list[str]:
    words = _WORD.findall((headline or "").lower())
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


class SectionModel:
    def __init__(self, rows: list[dict], sections: list[str]):
        self.sections = sections
        self.docs = Counter()
        self.words = {s: Counter() for s in sections}
        vocab = set()
        for r in rows:
            sec = r.get("section")
            head = r.get("clean_headline") or r.get("headline") or ""
            if sec not in self.words or not head.strip():
                continue
            self.docs[sec] += 1
            for t in tokens(head):
                self.words[sec][t] += 1
                vocab.add(t)
        self.vocab = len(vocab)
        self.totals = {s: sum(c.values()) for s, c in self.words.items()}
        self.n = sum(self.docs.values())

    @property
    def trained(self) -> bool:
        return sum(1 for s in self.sections if self.docs[s]) >= 2

    def predict(self, headline: str) -> tuple[str, float]:
        """Return (section, probability of that section)."""
        toks = tokens(headline)
        scores = {}
        for s in self.sections:
            if not self.docs[s]:
                continue
            lp = math.log(self.docs[s] / self.n)
            for t in toks:
                lp += math.log((self.words[s][t] + 1) / (self.totals[s] + self.vocab))
            scores[s] = lp
        best = max(scores, key=scores.get)
        top = scores[best]
        return best, 1.0 / sum(math.exp(v - top) for v in scores.values())
