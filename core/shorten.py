"""TinyURL shortening (same public endpoint pyshorteners uses)."""
import re

import requests

TINY_RE = re.compile(r"^https://tinyurl\.com/[A-Za-z0-9]+$")
API = "https://tinyurl.com/api-create.php"


class ShortenError(Exception):
    pass


def is_tinyurl(url: str) -> bool:
    return bool(TINY_RE.match((url or "").strip()))


def shorten(url: str, session=None, timeout: int = 10) -> str:
    url = (url or "").strip()
    if is_tinyurl(url):
        return url
    http = session or requests
    try:
        resp = http.get(API, params={"url": url}, timeout=timeout)
    except requests.RequestException as exc:
        raise ShortenError(f"TinyURL request failed: {exc.__class__.__name__}") from exc
    short = (resp.text or "").strip().replace("http://", "https://", 1)
    if resp.status_code != 200 or not is_tinyurl(short):
        raise ShortenError(f"TinyURL returned HTTP {resp.status_code}: {short[:80]!r}")
    return short
