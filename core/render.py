"""Text outputs. render_clean() is what gets pasted into the Apps Script."""
from datetime import date

from .config import all_sections
from .models import Item
from .quarter import quarter_label


def section_heading(section: str, rundown_date: date, cfg, quarter_override: str = "") -> str:
    base = cfg["sections"]["headings"][section]
    if section == "QUA":
        q = quarter_override.strip() or quarter_label(rundown_date, cfg["quarter"]["year_style"])
        base = f"{base} - {q}"
    return base + (":" if cfg["render"].get("heading_colon", True) else "")


def _nonempty(grouped, cfg):
    return [(s, grouped.get(s, [])) for s in all_sections(cfg) if grouped.get(s)]


def rundown_title(rundown_date: date, cfg) -> str:
    """'Daily Rundown: December 16, 2026' (no leading zero on the day)."""
    prefix = cfg["render"].get("title_prefix", "Daily Rundown")
    return f"{prefix}: {rundown_date:%B} {rundown_date.day}, {rundown_date.year}"


def render_clean(grouped: dict[str, list[Item]], rundown_date: date, cfg, quarter_override: str = "",
                 title: bool = True) -> str:
    """Title line and a blank line, then per section: heading, headline + link per item.

    Sections are separated by a blank line. title=False gives the sections only (Order preview).
    """
    blocks = [rundown_title(rundown_date, cfg)] if title else []
    for sec, its in _nonempty(grouped, cfg):
        lines = [section_heading(sec, rundown_date, cfg, quarter_override)]
        for it in its:
            lines += [it.headline.strip(), it.short_url.strip()]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def render_reference(grouped, rundown_date: date, cfg, prepared_by: str, quarter_override: str = "") -> str:
    out = [f"Daily Rundown reference – {rundown_date:%d %b %Y} – prepared by {prepared_by}", ""]
    for sec, its in _nonempty(grouped, cfg):
        out.append(section_heading(sec, rundown_date, cfg, quarter_override))
        for it in its:
            out.append(f"{it.position}. {it.headline}")
            out.append(f"   short:  {it.short_url}")
            out.append(f"   source: {it.source_url}")
            meta = [f"tier={it.tier}"]
            if it.fno_symbol:
                meta.append(f"F&O={it.fno_symbol}")
            if it.flags:
                meta.append("flags=" + ",".join(it.flags))
            out.append("   " + " | ".join(meta))
        out.append("")
    return "\n".join(out)
