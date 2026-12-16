"""Standard order inside each section: tier, then F&O names first, then input order."""
from .config import all_sections, tiers_for
from .models import UNCATEGORIZED, Item


def standard_order(items: list[Item], cfg) -> dict[str, list[Item]]:
    sections = all_sections(cfg) + [UNCATEGORIZED]
    grouped = {s: [] for s in sections}
    for idx, it in enumerate(items):
        if it.include:
            grouped.setdefault(it.section, []).append((idx, it))
    out = {}
    for sec, pairs in grouped.items():
        tiers = tiers_for(cfg, sec)

        def key(pair):
            idx, it = pair
            t = tiers.index(it.tier) if it.tier in tiers else len(tiers)
            return (t, 0 if it.fno_symbol else 1, idx)

        out[sec] = [it for _, it in sorted(pairs, key=key)]
    return out


def apply_positions(grouped: dict[str, list[Item]], suggested: bool = False) -> None:
    for sec, its in grouped.items():
        for pos, it in enumerate(its, 1):
            it.position = pos
            if suggested:
                it.suggested_position = pos


def grouped_by_position(items: list[Item], cfg) -> dict[str, list[Item]]:
    sections = all_sections(cfg) + [UNCATEGORIZED]
    out = {s: [] for s in sections}
    for it in items:
        if it.include:
            out.setdefault(it.section, []).append(it)
    for sec in out:
        out[sec].sort(key=lambda it: (it.position or 10**6))
    return out


def normalize_sections(items: list[Item], cfg) -> dict[str, list[Item]]:
    """Keep each section's order grouped by tier (as the Order tab shows it):
    stable sort by (tier, current position), then renumber 1..n."""
    grouped = grouped_by_position(items, cfg)
    for sec, its in grouped.items():
        tiers = tiers_for(cfg, sec)
        its.sort(key=lambda it: tiers.index(it.tier) if it.tier in tiers else len(tiers))
    apply_positions(grouped)
    return grouped


def move_to_position(section_items: list[Item], item: Item, position: int) -> list[Item]:
    """Move item to 1-based position in its section. It joins the tier group of
    the headline it lands next to, so the tier grouping stays intact."""
    rest = [it for it in section_items if it is not item]
    idx = max(0, min(position - 1, len(rest)))
    if rest:
        neighbour = rest[idx] if idx < len(rest) else rest[-1]
        item.tier = neighbour.tier
    rest.insert(idx, item)
    for pos, it in enumerate(rest, 1):
        it.position = pos
    return rest


def tier_label(cfg, tier: str) -> str:
    return cfg.get("tier_labels", {}).get(tier, tier.replace("_", " ").title())
