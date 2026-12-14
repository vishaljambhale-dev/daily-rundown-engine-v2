"""Fetch an article page and pull out its headline."""
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
    "Accept-Language": "en-IN,en;q=0.9",
}
BLOCKED_STATUSES = {401, 403, 429, 451}


def extract_headline(html: str) -> str | None:
    soup = BeautifulSoup(html or "", "html.parser")
    for attr, name in (("property", "og:title"), ("name", "twitter:title")):
        tag = soup.find("meta", attrs={attr: name})
        if tag and tag.get("content", "").strip():
            return tag["content"].strip()
    if soup.title and soup.title.get_text(strip=True):
        return soup.title.get_text(strip=True)
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        return h1.get_text(strip=True)
    return None


def fetch_headline(url: str, session=None, timeout: int = 12) -> tuple[str | None, str, str]:
    """Return (headline or None, final URL after redirects, error message or "")."""
    http = session or requests
    try:
        resp = http.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        return None, url, f"fetch failed: {exc.__class__.__name__}"
    final_url = getattr(resp, "url", url) or url
    if resp.status_code in BLOCKED_STATUSES:
        return None, final_url, f"blocked by site (HTTP {resp.status_code})"
    if resp.status_code >= 400:
        return None, final_url, f"HTTP {resp.status_code}"
    headline = extract_headline(resp.text)
    if not headline:
        return None, final_url, "no headline found on page"
    return headline, final_url, ""
