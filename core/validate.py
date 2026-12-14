"""Pre-export checks. Any error blocks the export."""
from .cleaning import has_suffix, suffix_pattern
from .config import all_sections
from .models import UNCATEGORIZED, Item
from .shorten import is_tinyurl


def validate(items: list[Item], cfg) -> list[str]:
    errors = []
    pattern = suffix_pattern(cfg["cleaning"]["publisher_suffixes"])
    allowed = set(all_sections(cfg))
    seen_urls: dict[str, str] = {}
    included = [it for it in items if it.include]
    if not included:
        return ["No headlines are included."]
    for it in included:
        label = (it.headline or it.source_url)[:70]
        if it.section == UNCATEGORIZED:
            errors.append(f"Not categorised yet: {label}")
        elif it.section not in allowed:
            errors.append(f"Unknown section {it.section!r}: {label}")
        if not it.headline.strip():
            errors.append(f"Missing headline: {it.source_url}")
        if "\n" in it.headline or "http" in it.headline.lower():
            errors.append(f"Headline contains a line break or a link: {label}")
        if has_suffix(it.headline, pattern):
            errors.append(f"Publisher tag still in headline: {label}")
        if not is_tinyurl(it.short_url):
            errors.append(f"Link is not a clean TinyURL ({it.short_url!r}): {label}")
        elif it.short_url in seen_urls:
            errors.append(f"Same link used twice: {label} / {seen_urls[it.short_url]}")
        else:
            seen_urls[it.short_url] = label
    return errors
