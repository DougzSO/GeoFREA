"""Texts of the limitations each tab cites (V3-05).

The ids are those the plan names for each tab (`docs/V3_PLAN.md`); the text is read from `docs/LIMITATIONS.md`, never retyped. The other texts of
the tab Data and limits are added by V3-17.
"""

from __future__ import annotations

import re
from pathlib import Path

from geofrea_platform.contract import LimitationItem, Limitations

TAB_LIMITATIONS: dict[str, tuple[str, ...]] = {
    "L-289": ("overview", "fleet_gap"),
    "L-313": ("overview", "fleet_gap"),
    "L-314": ("fleet_gap",),
    "L-317": ("potential", "expansion"),
    "L-054": ("cost",),
    "L-316": ("cost",),
}


def read_limitations(limitations_md: Path) -> Limitations:
    text = limitations_md.read_text(encoding="utf-8")
    items = []
    for lid, tabs in TAB_LIMITATIONS.items():
        match = re.search(rf"^\| {re.escape(lid)} \| (.+?) \|", text, flags=re.MULTILINE)
        if match is None:
            raise ValueError(f"{lid} is not in docs/LIMITATIONS.md")
        items.append(LimitationItem(id=lid, tabs=list(tabs), text=match.group(1).strip()))  # type: ignore[arg-type]
    return Limitations(source="docs/LIMITATIONS.md", items=items)
