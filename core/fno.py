"""Recognise NSE F&O companies named in a headline.

Accepted inputs:
  * NSE's permitted lot size file (columns include UNDERLYING and SYMBOL), or
  * a simple CSV with columns symbol,name.
Aliases (data/company_aliases.csv, columns alias,symbol) cover short forms such
as "M&M Fin" or "L&T" that the official names do not.
"""
import csv
import io
import re

INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}
_GENERIC_TAIL = {"limited", "ltd", "india", "industries", "corporation", "corp", "company",
                 "co", "enterprises", "services", "insurance", "the"}


def _norm(text: str) -> str:
    text = (text or "").lower().replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text).split())


def _name_keys(name: str) -> set[str]:
    words = _norm(name).split()
    keys = {" ".join(words)} if words else set()
    while words and words[-1] in _GENERIC_TAIL:
        words = words[:-1]
        if words:
            keys.add(" ".join(words))
    return keys


def parse_fno_csv(text: str) -> dict[str, str]:
    """Return {symbol: company name}."""
    reader = csv.reader(io.StringIO(text))
    rows = [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]
    if not rows:
        return {}
    header = [h.upper() for h in rows[0]]

    def col(*names):
        for n in names:
            for i, h in enumerate(header):
                if h == n:
                    return i
        return None

    sym_i, name_i = col("SYMBOL"), col("UNDERLYING", "NAME", "COMPANY")
    if sym_i is None or name_i is None:
        raise ValueError("F&O file needs SYMBOL and UNDERLYING (or name) columns")
    out = {}
    for r in rows[1:]:
        if len(r) <= max(sym_i, name_i):
            continue
        sym, name = r[sym_i].upper(), r[name_i]
        if not sym or sym in INDEX_SYMBOLS or sym == "SYMBOL":
            continue
        out[sym] = name
    return out


def parse_aliases_csv(text: str) -> dict[str, str]:
    out = {}
    for row in csv.DictReader(io.StringIO(text or "")):
        alias = (row.get("alias") or "").strip()
        sym = (row.get("symbol") or "").strip().upper()
        if alias and sym:
            out[alias] = sym
    return out


class FnoMatcher:
    def __init__(self, symbols: dict[str, str], aliases: dict[str, str] | None = None):
        self.symbols = symbols
        self._keys: list[tuple[str, str]] = []      # (normalised phrase, symbol)
        for sym, name in symbols.items():
            for k in _name_keys(name):
                self._keys.append((k, sym))
        for alias, sym in (aliases or {}).items():
            if sym in symbols:
                self._keys.append((_norm(alias), sym))
        self._keys.sort(key=lambda kv: len(kv[0]), reverse=True)   # longest match wins

    def match(self, headline: str) -> str:
        padded = f" {_norm(headline)} "
        for phrase, sym in self._keys:
            if phrase and f" {phrase} " in padded:
                return sym
        for sym in self.symbols:            # bare ticker written in capitals, e.g. "ONGC"
            if len(sym) >= 3 and sym.isalpha() and re.search(rf"\b{re.escape(sym)}\b", headline or ""):
                return sym
        return ""
