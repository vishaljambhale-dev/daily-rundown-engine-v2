"""Order tab list: wrapper for the HTML/JS component in components/order_list_frontend.

Lives in core/ so the app does not depend on a separate `components` package
(a missing components/__init__.py caused "cannot import name 'order_list'").
The frontend is plain HTML/JS speaking Streamlit's component protocol: no build step.
"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "components" / "order_list_frontend"
_component = None


def _declare():
    global _component
    if _component is None:
        import streamlit.components.v1 as components   # imported here so core/ tests run without Streamlit
        if not (FRONTEND / "index.html").exists():
            raise FileNotFoundError(f"missing {FRONTEND.relative_to(FRONTEND.parent.parent)}/index.html")
        _component = components.declare_component("order_list", path=str(FRONTEND))
    return _component


def order_list(rows, tiers, selected=None, max_height=560, key=None):
    """Sortable list for one section. Returns None until the user acts, then
    {nonce, order: [ids], tiers: {id: tier}, selected}. Arguments are cast to
    plain JSON types so nothing pandas- or numpy-typed reaches the browser."""
    rows = [{"id": str(r["id"]), "text": str(r["text"] or ""), "fno": str(r.get("fno") or ""),
             "tier": str(r.get("tier") or "other")} for r in rows]
    tiers = [{"key": str(t["key"]), "label": str(t["label"])} for t in tiers]
    return _declare()(rows=rows, tiers=tiers, selected=str(selected) if selected else None,
                      max_height=int(max_height), key=key, default=None)
