"""Custom Streamlit components shipped with the app (plain HTML/JS, no build step)."""
from pathlib import Path

import streamlit.components.v1 as components

_order_list = components.declare_component("order_list", path=str(Path(__file__).parent / "order_list"))


def order_list(rows, tiers, selected=None, max_height=560, key=None):
    """Sortable list for one section. Returns None until the user acts, then
    {nonce, order: [ids], tiers: {id: tier}, selected}."""
    return _order_list(rows=rows, tiers=tiers, selected=selected, max_height=max_height, key=key, default=None)
