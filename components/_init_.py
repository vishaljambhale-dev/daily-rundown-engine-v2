"""Custom Streamlit components shipped with the app (plain HTML/JS, no build step).

The frontend folder must not share a name with anything exported here: a folder
called `order_list` next to a function `order_list` made Python return the folder
(a module) instead of the function -> "TypeError: 'module' object is not callable".
"""
from pathlib import Path

import streamlit.components.v1 as components

_FRONTEND = Path(__file__).parent / "order_list_frontend"
_order_list = components.declare_component("order_list", path=str(_FRONTEND))


def order_list(rows, tiers, selected=None, max_height=560, key=None):
    """Sortable list for one section. Returns None until the user acts, then
    {nonce, order: [ids], tiers: {id: tier}, selected}. Arguments are cast to
    plain JSON types so nothing pandas- or numpy-typed reaches the browser."""
    rows = [{"id": str(r["id"]), "text": str(r["text"] or ""), "fno": str(r.get("fno") or ""),
             "tier": str(r.get("tier") or "other")} for r in rows]
    tiers = [{"key": str(t["key"]), "label": str(t["label"])} for t in tiers]
    return _order_list(rows=rows, tiers=tiers, selected=str(selected) if selected else None,
                       max_height=int(max_height), key=key, default=None)
